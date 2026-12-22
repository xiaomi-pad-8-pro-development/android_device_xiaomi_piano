/*
 * SPDX-License-Identifier: Apache-2.0
 *
 * Dedicated vendor daemon that forwards Focus Pen Pro (0x5081 / 0x3281)
 * 15-byte HID report 5 to vendor.xiaomi.hw.touchfeature.ITouchFeature
 * setModeLongValue(0, 1088, 15, report), keeping /dev/hidraw* out of
 * system_app.
 */

#define LOG_TAG "piano-pen-pressure"

#include <android-base/logging.h>
#include <android-base/unique_fd.h>
#include <android/binder_auto_utils.h>
#include <android/binder_ibinder.h>
#include <android/binder_manager.h>
#include <android/binder_parcel.h>

#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <linux/netlink.h>
#include <poll.h>
#include <signal.h>
#include <sys/socket.h>
#include <unistd.h>

#include <array>
#include <atomic>
#include <chrono>
#include <cstdint>
#include <cstring>
#include <string>

namespace {

constexpr const char* kTouchFeatureDescriptor =
        "vendor.xiaomi.hw.touchfeature.ITouchFeature";
constexpr const char* kTouchFeatureInstance =
        "vendor.xiaomi.hw.touchfeature.ITouchFeature/default";
// Stock V1 NDK transaction 8: int setModeLongValue(int, int, int, in int[])
constexpr transaction_code_t kSetModeLongValue = FIRST_CALL_TRANSACTION + 7;
constexpr int32_t kTouchId = 0;
constexpr int32_t kModePenPressure = 1088;
constexpr size_t kReportLength = 15;
constexpr uint8_t kReportId = 5;

constexpr const char* kHidIds[] = {
        "0005:0022:5081.",  // Xiaomi Focus Pen Pro
        "0005:0022:3281.",  // POCO Focus Pen Pro
};

std::atomic<bool> gRunning{true};

void handleSignal(int) {
    gRunning.store(false);
}

void* onCreate(void* args) {
    return args;
}

void onDestroy(void*) {}

binder_status_t onTransact(AIBinder*, transaction_code_t, const AParcel*, AParcel*) {
    return STATUS_UNKNOWN_TRANSACTION;
}

class TouchFeatureClient {
  public:
    TouchFeatureClient()
        : mClass(AIBinder_Class_define(kTouchFeatureDescriptor, onCreate, onDestroy, onTransact)) {}

    bool sendPressureReport(const std::array<int32_t, kReportLength>& report) {
        if (!ensureBinder()) return false;

        AParcel* in = nullptr;
        if (AIBinder_prepareTransaction(mBinder.get(), &in) != STATUS_OK) {
            mBinder.set(nullptr);
            return false;
        }
        binder_status_t st = AParcel_writeInt32(in, kTouchId);
        if (st == STATUS_OK) st = AParcel_writeInt32(in, kModePenPressure);
        if (st == STATUS_OK) st = AParcel_writeInt32(in, static_cast<int32_t>(report.size()));
        if (st == STATUS_OK) {
            st = AParcel_writeInt32Array(in, report.data(), static_cast<int32_t>(report.size()));
        }
        if (st != STATUS_OK) {
            AParcel_delete(in);
            mBinder.set(nullptr);
            return false;
        }

        AParcel* out = nullptr;
        st = AIBinder_transact(mBinder.get(), kSetModeLongValue, &in, &out, 0);
        if (st != STATUS_OK) {
            mBinder.set(nullptr);
            if (out != nullptr) AParcel_delete(out);
            return false;
        }

        int32_t exceptionCode = -1;
        int32_t halResult = -1;
        bool ok = false;
        if (out != nullptr && AParcel_readInt32(out, &exceptionCode) == STATUS_OK &&
            exceptionCode == 0 && AParcel_readInt32(out, &halResult) == STATUS_OK) {
            ok = (halResult == 0);
        }
        if (out != nullptr) AParcel_delete(out);
        return ok;
    }

  private:
    bool ensureBinder() {
        if (mBinder.get() != nullptr && AIBinder_isAlive(mBinder.get())) return true;
        // Reports come many times a second. Look the service up at most once a second.
        auto now = std::chrono::steady_clock::now();
        if (now - mLastLookup < std::chrono::seconds(1)) return false;
        mLastLookup = now;
        mBinder.set(AServiceManager_checkService(kTouchFeatureInstance));
        if (mBinder.get() == nullptr) return false;
        if (!AIBinder_associateClass(mBinder.get(), mClass)) {
            LOG(ERROR) << "Unexpected interface on " << kTouchFeatureInstance;
            mBinder.set(nullptr);
            return false;
        }
        return true;
    }

    AIBinder_Class* mClass;
    ndk::SpAIBinder mBinder;
    std::chrono::steady_clock::time_point mLastLookup{};
};

bool matchesPenHidId(const std::string& path) {
    for (const char* id : kHidIds) {
        if (path.find(id) != std::string::npos) return true;
    }
    return false;
}

std::string findPenHidrawNode() {
    DIR* dir = opendir("/sys/class/hidraw");
    if (dir == nullptr) return {};

    std::string result;
    struct dirent* ent = nullptr;
    char target[PATH_MAX];
    while ((ent = readdir(dir)) != nullptr) {
        if (std::strncmp(ent->d_name, "hidraw", 6) != 0) continue;
        std::string linkPath = std::string("/sys/class/hidraw/") + ent->d_name;
        ssize_t len = readlink(linkPath.c_str(), target, sizeof(target) - 1);
        if (len <= 0) continue;
        target[len] = '\0';
        if (matchesPenHidId(std::string(target, static_cast<size_t>(len)))) {
            result = std::string("/dev/") + ent->d_name;
            break;
        }
    }
    closedir(dir);
    return result;
}

android::base::unique_fd openUeventSocket() {
    android::base::unique_fd fd(
            socket(PF_NETLINK, SOCK_DGRAM | SOCK_CLOEXEC | SOCK_NONBLOCK, NETLINK_KOBJECT_UEVENT));
    if (fd < 0) return {};

    struct sockaddr_nl addr {};
    addr.nl_family = AF_NETLINK;
    addr.nl_pid = getpid();
    addr.nl_groups = 1;
    if (bind(fd.get(), reinterpret_cast<struct sockaddr*>(&addr), sizeof(addr)) != 0) {
        return {};
    }
    return fd;
}

void drainUevents(int ueventFd) {
    char buf[4096];
    while (recv(ueventFd, buf, sizeof(buf), MSG_DONTWAIT) > 0) {
    }
}

void runReader(const std::string& node, TouchFeatureClient& client) {
    android::base::unique_fd fd(open(node.c_str(), O_RDONLY | O_NONBLOCK | O_CLOEXEC));
    if (fd < 0) {
        LOG(WARNING) << "Cannot open " << node << ": " << std::strerror(errno);
        return;
    }

    LOG(INFO) << "Forwarding pen pressure reports from " << node;
    std::array<uint8_t, 64> raw{};
    std::array<int32_t, kReportLength> report{};
    struct pollfd pfd {
            .fd = fd.get(),
            .events = POLLIN,
            .revents = 0,
    };
    uint64_t failures = 0;

    while (gRunning.load()) {
        // SIGTERM and removing the pen both end the wait.
        int rc = poll(&pfd, 1, -1);
        if (rc < 0) {
            if (errno == EINTR) continue;
            break;
        }
        if ((pfd.revents & (POLLHUP | POLLERR | POLLNVAL)) != 0) break;

        ssize_t count = read(fd.get(), raw.data(), raw.size());
        if (count < 0) {
            if (errno == EAGAIN || errno == EINTR) continue;
            break;
        }
        if (count == 0) break;
        if (static_cast<size_t>(count) != kReportLength || raw[0] != kReportId) continue;

        for (size_t i = 0; i < kReportLength; ++i) {
            report[i] = static_cast<int32_t>(raw[i]);
        }
        // A refused report is dropped; keep reading. Log the first failure of a
        // run and then every 1000th, not every report.
        if (!client.sendPressureReport(report)) {
            if (++failures == 1 || failures % 1000 == 0)
                LOG(WARNING) << "TouchFeature refused pen pressure reports (" << failures << ")";
        } else if (failures != 0) {
            LOG(INFO) << "TouchFeature accepts pen pressure reports again after " << failures
                      << " refused";
            failures = 0;
        }
    }
    LOG(INFO) << "Stopped pen pressure reader for " << node;
}

}  // namespace

int main(int, char** argv) {
    android::base::InitLogging(argv, android::base::LogdLogger(android::base::SYSTEM));
    signal(SIGTERM, handleSignal);
    signal(SIGINT, handleSignal);

    TouchFeatureClient client;
    android::base::unique_fd ueventFd = openUeventSocket();

    while (gRunning.load()) {
        std::string node = findPenHidrawNode();
        if (!node.empty()) {
            runReader(node, client);
            if (gRunning.load()) usleep(500 * 1000);
            continue;
        }

        if (ueventFd >= 0) {
            struct pollfd pfd {
                    .fd = ueventFd.get(),
                    .events = POLLIN,
                    .revents = 0,
            };
            int rc = poll(&pfd, 1, 5000);
            if ((rc < 0 && errno != EINTR) ||
                (rc > 0 && (pfd.revents & (POLLERR | POLLHUP | POLLNVAL)))) {
                // A failed socket stays pollable. Fall back to timed discovery.
                ueventFd.reset();
            } else if (rc > 0 && (pfd.revents & POLLIN)) {
                drainUevents(ueventFd.get());
            }
        } else {
            sleep(2);
            if (gRunning.load()) ueventFd = openUeventSocket();
        }
    }
    return 0;
}

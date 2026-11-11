#pragma once
// Shared memory between uAndroid Webcam (writes frames) and the uAndroid Camera media source
// (reads them). The media source runs inside Windows' camera service, which is the only side
// allowed to create a section every session can see; it grants the signed-in user write access.
// camdevice.py mirrors this layout (MFCameraOut) - keep the two in step.

#include <stdint.h>

#define UACAM_SHARED_GLOBAL L"Global\\uAndroidCamera.Frames"
#define UACAM_SHARED_LOCAL L"Local\\uAndroidCamera.Frames"    // same-session fallback (tests)
#define UACAM_MAGIC 0x46434155u                                 // "UACF"
#define UACAM_VERSION 1u
#define UACAM_MAX_W 3840u
#define UACAM_MAX_H 2160u
#define UACAM_HEADER 4096u                                      // pixels start here
#define UACAM_SIZE (UACAM_HEADER + UACAM_MAX_W * UACAM_MAX_H * 4u)

struct UacamHeader
{
    uint32_t magic;                 // set by the creator
    uint32_t version;
    uint32_t want_w, want_h;        // camera: the size the app using the camera negotiated
    uint32_t want_fps;
    uint32_t w, h;                  // uAndroid Webcam: the frame in the buffer, BGRA, top row first
    uint32_t reserved0;
    volatile int64_t seq;           // uAndroid Webcam: odd while a frame is being written
    volatile int64_t writer_tick;   // uAndroid Webcam: GetTickCount64() of the last frame
    volatile int64_t reader_tick;   // camera: GetTickCount64() of the last request
};
static_assert(sizeof(UacamHeader) == 56, "shared header layout");

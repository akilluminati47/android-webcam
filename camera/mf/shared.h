#pragma once
// Shared memory between uAndroid Webcam (writes frames) and the uAndroid Camera media source
// (reads them). The media source runs inside Windows' camera service, which is the only side
// allowed to create a section every session can see; it grants the signed-in user write access.
// camdevice.py mirrors this layout (MFCameraOut) - keep the two in step.
//
// Windows gives every app that opens the camera the same one stream, so there is one size and
// format to serve at a time: the camera says what that is (want_*), uAndroid Webcam renders
// exactly that, and the camera only copies. Nothing is scaled or converted in the service.
//
// Next to the memory is an event of the same name plus ".New": uAndroid Webcam sets it after
// each frame it writes, and the camera hands that frame to the apps at once.

#include <stdint.h>

#ifndef UACAM_SHARED_GLOBAL                                     // dev/camtest.cpp uses its own names
#define UACAM_SHARED_GLOBAL L"Global\\uAndroidCamera.Frames"
#define UACAM_SHARED_LOCAL L"Local\\uAndroidCamera.Frames"    // same-session fallback
#endif
#define UACAM_MAGIC 0x46434155u                                 // "UACF"
#define UACAM_VERSION 2u
#define UACAM_MAX_W 3840u
#define UACAM_MAX_H 2160u
#define UACAM_HEADER 4096u                                      // pixels start here
#define UACAM_SIZE (UACAM_HEADER + UACAM_MAX_W * UACAM_MAX_H * 4u)

// pixel formats, rows packed (no padding), top row first
#define UACAM_BGRA 0u                                           // 4 bytes a pixel
#define UACAM_NV12 1u                                           // Y plane, then interleaved UV at half size

struct UacamHeader
{
    uint32_t magic;                 // set by the creator
    uint32_t version;
    uint32_t want_w, want_h;        // camera: the size the apps using the camera get
    uint32_t want_fps;
    uint32_t w, h;                  // uAndroid Webcam: the frame in the buffer
    uint32_t fmt;                   // uAndroid Webcam: its format (UACAM_*)
    volatile int64_t seq;           // uAndroid Webcam: odd while a frame is being written
    volatile int64_t writer_tick;   // uAndroid Webcam: GetTickCount64() of the last frame
    volatile int64_t reader_tick;   // camera: GetTickCount64() of the last request
    uint32_t want_fmt;              // camera: the format the apps get (UACAM_*)
    uint32_t reserved;
};
static_assert(sizeof(UacamHeader) == 64, "shared header layout");

# -*- coding: utf-8 -*-
"""测试 MuMu 官方 external_renderer_ipc.dll 共享内存截图（延迟 / 画面正确性）。"""
import ctypes
import os
import time

import cv2
import numpy as np

INSTALL = r"F:\MuMuPlayer"
DLL_CANDIDATES = [
    os.path.join(INSTALL, "nx_main", "sdk", "external_renderer_ipc.dll"),
    os.path.join(INSTALL, "nx_device", "15.0", "shell", "sdk", "external_renderer_ipc.dll"),
    os.path.join(INSTALL, "shell", "sdk", "external_renderer_ipc.dll"),
    os.path.join(INSTALL, "nx_device", "12.0", "shell", "sdk", "external_renderer_ipc.dll"),
]


def main():
    dll = next((p for p in DLL_CANDIDATES if os.path.exists(p)), None)
    print("DLL:", dll)
    if dll is None:
        return
    for p in (os.path.dirname(dll), INSTALL):
        try:
            os.add_dll_directory(p)
        except Exception:
            pass
    nemu = ctypes.CDLL(dll)
    nemu.nemu_connect.restype = ctypes.c_int
    nemu.nemu_connect.argtypes = [ctypes.c_wchar_p, ctypes.c_int]
    nemu.nemu_disconnect.argtypes = [ctypes.c_int]
    nemu.nemu_capture_display.restype = ctypes.c_int
    nemu.nemu_capture_display.argtypes = [
        ctypes.c_int, ctypes.c_uint, ctypes.c_int,
        ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int),
        ctypes.POINTER(ctypes.c_ubyte),
    ]

    for idx in (2, 0):
        handle = nemu.nemu_connect(INSTALL, idx)
        print("connect", idx, "->", handle)
        if handle <= 0:
            continue
        w = ctypes.c_int(0)
        h = ctypes.c_int(0)
        r = nemu.nemu_capture_display(handle, 0, 0, ctypes.byref(w), ctypes.byref(h), None)
        print("display size: r=%d %dx%d" % (r, w.value, h.value))
        if r == 0 and w.value > 0 and h.value > 0:
            buf = (ctypes.c_ubyte * (w.value * h.value * 4))()
            t0 = time.time()
            for _ in range(10):
                r = nemu.nemu_capture_display(handle, 0, w.value * h.value * 4,
                                              ctypes.byref(w), ctypes.byref(h), buf)
            dt = (time.time() - t0) / 10.0
            arr = np.frombuffer(buf, np.uint8).reshape((h.value, w.value, 4))[::-1, :, :]
            img = cv2.cvtColor(arr, cv2.COLOR_RGBA2BGR)
            out = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                               "..", "data", "sdk_%d.png" % idx)
            cv2.imencode(".png", img)[1].tofile(out)
            print("capture r=%d avg=%.1fms %dx%d -> %s" % (r, dt * 1000, w.value, h.value, out))
        nemu.nemu_disconnect(handle)
        print("---")


if __name__ == "__main__":
    main()

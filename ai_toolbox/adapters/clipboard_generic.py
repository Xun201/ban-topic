# -*- coding: utf-8 -*-
"""剪贴板通用 adapter：所有未知平台的兜底。零平台适配——写剪贴板+模拟 Ctrl+V。
算法与悬浮窗工具既有写入逻辑同源（同一套时序，不重写）。"""
import ctypes
import time

import win32api
import win32clipboard
import win32con

from .base import AdapterBase


def _get_clipboard_text():
    win32clipboard.OpenClipboard()
    try:
        if not win32clipboard.IsClipboardFormatAvailable(win32clipboard.CF_UNICODETEXT):
            return None
        return win32clipboard.GetClipboardData(win32clipboard.CF_UNICODETEXT) or None
    finally:
        win32clipboard.CloseClipboard()


def _set_clipboard_text(text):
    cleaned = "".join(ch for ch in str(text) if ch >= " " or ch in "\t\n\r")
    win32clipboard.OpenClipboard()
    try:
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardData(win32clipboard.CF_UNICODETEXT, cleaned)
    finally:
        win32clipboard.CloseClipboard()


def _send_ctrl_v():
    VK_CONTROL, VK_V = 0x11, 0x56
    win32api.keybd_event(VK_CONTROL, 0, 0, 0)
    time.sleep(0.03)
    win32api.keybd_event(VK_V, 0, 0, 0)
    time.sleep(0.03)
    win32api.keybd_event(VK_V, 0, 2, 0)          # KEYEVENTF_KEYUP
    win32api.keybd_event(VK_CONTROL, 0, 2, 0)


class ClipboardGenericAdapter(AdapterBase):
    id = "clipboard"
    name = "剪贴板通用"
    priority = 999                 # 永远最后兜底
    caps = {"insert": True, "read": False, "observe": False}

    def detect(self):
        return self.id             # 永远命中（兜底）

    def insert(self, text):
        old = _get_clipboard_text()
        _set_clipboard_text(text)
        time.sleep(0.05)
        _send_ctrl_v()
        time.sleep(0.45)
        try:
            if old:
                _set_clipboard_text(old)
        except Exception:
            pass
        return True

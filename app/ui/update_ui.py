# -*- coding: utf-8 -*-
"""更新流程 UI：检查 → 提示 → 下载（带进度）→ 覆盖并重启。

线程模型：网络/下载全在 QThread 里，进度用信号回主线程（和「停止单项」踩过的
坑一样：绝不在 UI 线程里 join 或做阻塞 IO）。
"""
import os

from PySide6.QtCore import QObject, QThread, QTimer, Signal
from PySide6.QtWidgets import (QApplication, QDialog, QMessageBox, QProgressDialog)

from ..core import updater
from ..version import APP_VERSION
from .announce_ui import AnnounceDialog

APP_TITLE = "小鸡辅助"


class _CheckWorker(QThread):
    done = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.result = {}

    def run(self):
        try:
            r = updater.check()
            # 顺便判断能不能走增量（只读几 KB 的清单），UI 里直接显示「增量 X MB」
            if r.get("ok") and r.get("has_new"):
                try:
                    r["plan"] = updater.prepare_delta(r)
                except Exception as e:
                    r["plan"] = {"mode": "full", "reason": str(e)}
            self.result = r
        except Exception as e:                       # 兜底，绝不把线程炸掉
            self.result = {"ok": False, "has_new": False, "current": APP_VERSION,
                           "msg": "检查更新失败：%s" % e}
        try:
            self.done.emit(self.result)
        except Exception:
            pass


class _DownloadWorker(QThread):
    done = Signal(bool, str)
    progress = Signal(int, int)      # done, total（字节）

    def __init__(self, info, parent=None):
        super().__init__(parent)
        self.info = info

    def run(self):
        try:
            path = updater.download_to_temp(
                self.info, progress=lambda d, t: self.progress.emit(int(d), int(t or 0)))
            self.done.emit(True, path)
        except Exception as e:
            self.done.emit(False, str(e))


class _DeltaWorker(QThread):
    """增量下载：exe 补丁 + 变化文件包 → 在本地拼出 stage 目录。"""
    done = Signal(bool, str)
    progress = Signal(int, int)

    def __init__(self, plan, parent=None):
        super().__init__(parent)
        self.plan = plan

    def run(self):
        try:
            patch, delta = updater.download_delta(
                self.plan, progress=lambda d, t: self.progress.emit(int(d), int(t or 0)))
            stage = updater.build_delta_stage(self.plan, patch, delta)
            self.done.emit(True, stage)
        except Exception as e:
            self.done.emit(False, str(e))


class UpdateFlow(QObject):
    """一个窗口只用一个实例；内部串行，避免重复弹窗。"""

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self._checking = False
        self._downloading = False
        self._dlg = None

    # ---------------- 检查
    def _toast(self, msg, ms=8000):
        """轻提示：优先走托盘气泡，避免给主窗口凭空加一条状态栏。"""
        try:
            tray = getattr(self.win, "tray", None)
            if tray is not None and msg:
                tray.showMessage(APP_TITLE, msg, getattr(tray, "Information", 1), ms)
        except Exception:
            pass

    def start(self, manual=False):
        if self._checking or self._downloading:
            return
        if not updater.is_configured():
            if manual:
                QMessageBox.information(
                    self.win, APP_TITLE,
                    "当前版本 v%s。\n\n还没配置更新源（res/update.json 里的 owner/repo），"
                    "配好之后这里会自动检查新版本。" % APP_VERSION)
            return
        self._checking = True
        if manual:
            self._toast("正在检查更新…", 3000)
        self._w = _CheckWorker(self)
        self._w.done.connect(lambda r: self._on_checked(r, manual))
        self._w.start()

    def _on_checked(self, r, manual):
        self._checking = False
        self._toast(r.get("msg") or "", 6000)
        if not r.get("ok"):
            if manual:
                QMessageBox.warning(self.win, APP_TITLE, r.get("msg") or "检查更新失败")
            return
        if not r.get("has_new"):
            if manual:
                QMessageBox.information(
                    self.win, APP_TITLE,
                    "已是最新版本 v%s" % (r.get("current") or APP_VERSION))
            return
        notes = (r.get("notes") or "").strip()
        plan = r.get("plan") or {"mode": "full"}
        size = r.get("size") or 0
        latest = str(r.get("latest") or "").lstrip("vV")
        cur = r.get("current") or APP_VERSION
        if plan.get("mode") == "delta":
            size_txt = ("增量更新：约 %.1f MB（只下载改动的部分，%d 个文件）"
                        % (plan.get("size", 0) / 1048576.0, plan.get("changed") or 0))
        else:
            size_txt = "全量更新：%.1f MB%s" % (
                size / 1048576.0,
                ("（%s）" % plan["reason"]) if plan.get("reason") else "")
        # 记住这一版的公告：更新完首次启动再展示一次「本次更新了哪些」
        try:
            uc = updater.load_config()
            uc["announce_version"] = latest
            uc["announce_notes"] = r.get("notes") or ""
            uc["announce_seen"] = ""
            updater.save_config(uc)
        except Exception:
            pass
        # ★ 2026-12-24 用户：检测到更新也要有公告跳出来告诉玩家更新了哪些
        try:
            dlg = AnnounceDialog(
                self.win, latest, notes, mode="found",
                extra="当前 v%s  →  新版本 v%s · %s" % (cur, latest, size_txt))
            ret = dlg.exec()
        except Exception:
            ret = QDialog.Rejected
        if ret == QDialog.Accepted:
            self._start_download(r, plan)

    # ---------------- 下载
    def _start_download(self, info, plan=None):
        self._downloading = True
        mode = (plan or {}).get("mode", "full")
        dlg = QProgressDialog("正在下载更新包…", "取消", 0, 100, self.win)
        dlg.setWindowTitle(APP_TITLE + " 更新")
        dlg.setMinimumDuration(0)
        dlg.setAutoClose(False)
        dlg.setAutoReset(False)
        dlg.setValue(0)
        self._dlg = dlg
        if mode == "delta":
            self._w2 = _DeltaWorker(plan, self)
        else:
            self._w2 = _DownloadWorker(info, self)
        self._w2.progress.connect(self._on_progress)
        self._w2.done.connect(lambda ok, msg: self._on_downloaded(ok, msg, info, mode))
        self._w2.start()

    def _on_progress(self, done, total):
        if not self._dlg:
            return
        if total > 0:
            self._dlg.setMaximum(100)
            self._dlg.setValue(min(100, int(done * 100 / total)))
            self._dlg.setLabelText("正在下载更新包… %.1f / %.1f MB"
                                   % (done / 1048576.0, total / 1048576.0))
        else:
            self._dlg.setLabelText("正在下载更新包… %.1f MB" % (done / 1048576.0))

    def _on_downloaded(self, ok, msg, info, mode="full"):
        self._downloading = False
        if self._dlg:
            self._dlg.close()
            self._dlg = None
        if not ok:
            QMessageBox.warning(self.win, APP_TITLE, "更新包下载失败：\n%s" % msg)
            return
        # 有任务在跑先让用户确认（更新会重启程序，挂机中断）
        busy = getattr(self.win, "cards", None) or []
        running = any(getattr(c, "runner", None) and c.runner.is_running() for c in busy)
        if running:
            ret = QMessageBox.question(
                self.win, APP_TITLE,
                "还有账号在挂机。立即更新会中断当前任务，更新完需要重新点「开始」。\n\n"
                "仍然现在更新？", QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if ret != QMessageBox.Yes:
                return
        # 先弹「更新公告」（展示本次更新内容 + 倒计时自动重启），读完再覆盖并退出：
        # 公告是模态的，必须放在 apply 之前；apply 之后 600ms 就退出，不能等用户点按钮。
        ver = str(info.get("latest") or info.get("version") or "").lstrip("vV")
        try:
            ad = AnnounceDialog(self.win, ver, info.get("notes") or "",
                                mode="update", seconds=10)
            ad.exec()
        except Exception:
            pass
        if mode == "delta":
            ok2, msg2 = updater.apply_delta_from_dir(msg)
        else:
            ok2, msg2 = updater.apply_update(msg, expect_sha=info.get("sha256") or None)
        if not ok2:
            QMessageBox.warning(self.win, APP_TITLE, "更新失败：\n%s" % msg2)
            return
        QTimer.singleShot(600, self._quit_for_update)

    def _quit_for_update(self):
        app = QApplication.instance()
        if app is not None:
            app.quit()
        # 兜底：主窗口若被托盘拦下退出，强制结束进程让批处理能覆盖 exe
        QTimer.singleShot(4000, lambda: os._exit(0))

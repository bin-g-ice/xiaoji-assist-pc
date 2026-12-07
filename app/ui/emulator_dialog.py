# -*- coding: utf-8 -*-
"""模拟器实例管理：列出 MuMu 多开实例、查看/修改配置、新建实例、直接开 Root、启动选定实例。

通过 MuMuManager.exe 完成：
  info -v all                   列出实例（名称/安卓版本/运行状态/adb 端口）
  setting -v <i> -a             读取实例全部配置
  setting -v <i> -k k -val v    修改配置（名称/分辨率/CPU/内存/root_permission）
  create -v <i>                 新建实例
  control -v <i> launch         启动实例
"""
import json
import os
import subprocess
import threading
import time

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFormLayout, QHBoxLayout, QInputDialog,
    QLabel, QLineEdit, QMessageBox, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

RES_PRESETS = [
    ("竖屏 1080×1920（推荐）", 1080, 1920, 480),
    ("竖屏 720×1280", 720, 1280, 320),
    ("竖屏 540×960", 540, 960, 240),
    ("横屏 1920×1080", 1920, 1080, 480),
]


def _lbl(text):
    lb = QLabel(text)
    lb.setStyleSheet("color:#DDE0EA; font-size:12px;")
    return lb


class _Stepper(QWidget):
    """轻量步进器（对话框内使用）。"""

    def __init__(self, value, minv, maxv):
        super().__init__()
        self.minv, self.maxv, self._v = minv, maxv, int(value)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        btn_m = QPushButton("−")
        btn_m.setFixedSize(28, 26)
        btn_m.clicked.connect(lambda: self._set(self._v - 1))
        self.lb = QLabel(str(self._v))
        self.lb.setAlignment(Qt.AlignCenter)
        self.lb.setFixedWidth(46)
        self.lb.setStyleSheet("color:#EAECF5; font-weight:bold;")
        btn_p = QPushButton("+")
        btn_p.setFixedSize(28, 26)
        btn_p.clicked.connect(lambda: self._set(self._v + 1))
        lay.addWidget(btn_m)
        lay.addWidget(self.lb)
        lay.addWidget(btn_p)

    def _set(self, v):
        self._v = min(self.maxv, max(self.minv, int(v)))
        self.lb.setText(str(self._v))

    def value(self):
        return self._v


class EmulatorDialog(QDialog):
    refreshed = Signal()
    created = Signal(str)

    def __init__(self, parent, mgr_path, current_serial, on_start):
        super().__init__(parent)
        # 优先用同目录的 mumu-cli.exe：纯命令行，不会弹出 MuMuManager GUI 窗口
        cli = os.path.join(os.path.dirname(mgr_path), "mumu-cli.exe")
        self.mgr = cli if os.path.isfile(cli) else mgr_path
        self.current_serial = current_serial or ""
        self.on_start = on_start
        self.rows = []
        self._config = {}
        self._focus_index = None
        self._last_error = ""
        self.setWindowTitle("模拟器实例管理")
        self.setMinimumSize(760, 560)
        self._build()
        self.refreshed.connect(self._load_list)
        self.created.connect(self._on_created)
        self._load_list()

    # ---------------- UI ----------------
    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 12)
        root.setSpacing(10)

        top = QHBoxLayout()
        title = QLabel("MuMu 实例")
        title.setStyleSheet("font-size:16px; font-weight:bold; color:#FFFFFF;")
        top.addWidget(title)
        note = QLabel("当前账号：" + (self.current_serial or "未绑定"))
        note.setStyleSheet("color:#A7ADBF;")
        top.addWidget(note)
        top.addStretch(1)
        btn_refresh = QPushButton("刷新")
        btn_refresh.clicked.connect(self._load_list)
        top.addWidget(btn_refresh)
        root.addLayout(top)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["索引", "名称", "安卓版本", "状态", "ADB 端口"])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.itemSelectionChanged.connect(self._on_select)
        self.table.setMinimumHeight(160)
        root.addWidget(self.table, 1)

        form_box = QWidget()
        form = QFormLayout(form_box)
        form.setContentsMargins(0, 6, 0, 0)
        form.setSpacing(8)
        self.ed_name = QLineEdit()
        form.addRow(_lbl("实例名称"), self.ed_name)
        res_row = QHBoxLayout()
        self.cb_res = QComboBox()
        for label, w, h, dpi in RES_PRESETS:
            self.cb_res.addItem(label, (w, h, dpi))
        self.cb_res.addItem("自定义", (0, 0, 480))
        self.cb_res.currentIndexChanged.connect(self._on_res_preset)
        res_row.addWidget(self.cb_res, 1)
        res_row.addWidget(_lbl("宽"))
        self.sp_w = _Stepper(1080, 320, 4096)
        res_row.addWidget(self.sp_w)
        res_row.addWidget(_lbl("高"))
        self.sp_h = _Stepper(1920, 320, 4096)
        res_row.addWidget(self.sp_h)
        form.addRow(_lbl("分辨率"), res_row)
        perf_row = QHBoxLayout()
        perf_row.addWidget(_lbl("CPU 核数"))
        self.sp_cpu = _Stepper(4, 1, 16)
        perf_row.addWidget(self.sp_cpu)
        perf_row.addSpacing(16)
        perf_row.addWidget(_lbl("内存 GB"))
        self.sp_mem = _Stepper(4, 1, 32)
        perf_row.addWidget(self.sp_mem)
        perf_row.addStretch(1)
        self.cb_root = QCheckBox("开启 Root 权限（root_permission）")
        perf_row.addWidget(self.cb_root)
        form.addRow(_lbl("性能"), perf_row)
        root.addWidget(form_box)

        hint = QLabel("Root、分辨率等设置保存后，重启实例生效；新建实例首次启动较慢，请耐心等待。")
        hint.setStyleSheet("color:#8A91A8; font-size:11px;")
        root.addWidget(hint)

        bottom = QHBoxLayout()
        self.btn_create = QPushButton("＋ 新建实例")
        self.btn_create.clicked.connect(lambda: self._create_instance(False))
        bottom.addWidget(self.btn_create)
        self.btn_quick = QPushButton("⚡ 推荐配置一键创建")
        self.btn_quick.clicked.connect(lambda: self._create_instance(True))
        bottom.addWidget(self.btn_quick)
        bottom.addStretch(1)
        self.lb_status = QLabel("")
        self.lb_status.setStyleSheet("color:#A7ADBF;")
        bottom.addWidget(self.lb_status)
        btn_save = QPushButton("保存设置")
        btn_save.clicked.connect(self._save_settings)
        bottom.addWidget(btn_save)
        btn_start = QPushButton("启动选中实例")
        btn_start.setObjectName("primary")
        btn_start.clicked.connect(self._start_selected)
        bottom.addWidget(btn_start)
        root.addLayout(bottom)

    # ---------------- MuMuManager ----------------
    def _mgr(self, args, timeout=30):
        try:
            r = subprocess.run([self.mgr] + args, capture_output=True, timeout=timeout,
                               creationflags=0x08000000)
            return r.stdout.decode("utf-8", "replace")
        except Exception as e:
            self._last_error = str(e)
            return ""

    def _find_free_index(self):
        """逐个 info 探测不存在的实例索引（不存在时返回 errcode -200，无 index 字段）。"""
        for idx in range(0, 64):
            out = self._mgr(["info", "-v", str(idx)], timeout=10)
            if not (out.strip() and '"index"' in out):
                return idx
        return None

    def _load_list(self):
        # ★ 不用 `info -v all`：某个实例异常时管理器会卡死，整条命令永不返回。
        #   逐个实例查（每个 0.1 秒级），坏实例不影响其它实例。
        try:
            from ..core import mumusdk
            self.rows = mumusdk.list_instances()
        except Exception:
            self.rows = []
        self.table.setRowCount(len(self.rows))
        for i, row in enumerate(self.rows):
            state = "运行中" if row.get("is_process_started") else "已停止"
            port = row.get("adb_port")
            vals = [str(row.get("index", "")), row.get("name", ""),
                    row.get("android_version", ""), state,
                    str(port) if port else "—"]
            for c, v in enumerate(vals):
                item = QTableWidgetItem(v)
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(i, c, item)
        if self._focus_index is not None:
            for i, row in enumerate(self.rows):
                if str(row.get("index", "")) == str(self._focus_index):
                    self.table.selectRow(i)
                    break
            self._focus_index = None
        elif self.rows:
            self.table.selectRow(0)

    def _selected_index(self):
        s = self.table.currentRow()
        if 0 <= s < len(self.rows):
            return int(self.rows[s].get("index", 0))
        return None

    def _on_select(self):
        idx = self._selected_index()
        if idx is None:
            return
        out = self._mgr(["setting", "-v", str(idx), "-a"])
        try:
            cfg = json.loads(out) if out.strip() else {}
        except Exception:
            cfg = {}
        self._config = cfg
        self.ed_name.setText(cfg.get("player_name", ""))
        try:
            w = int(float(cfg.get("resolution_width.custom", 1080)))
            h = int(float(cfg.get("resolution_height.custom", 1920)))
        except Exception:
            w, h = 1080, 1920
        self.sp_w._set(w)
        self.sp_h._set(h)
        preset_idx = self.cb_res.count() - 1
        for i, (_, pw, ph, _dpi) in enumerate(RES_PRESETS):
            if (pw, ph) == (w, h):
                preset_idx = i
                break
        self.cb_res.blockSignals(True)
        self.cb_res.setCurrentIndex(preset_idx)
        self.cb_res.blockSignals(False)
        try:
            cpu = int(float(cfg.get("performance_cpu.custom", 4)))
        except Exception:
            cpu = 4
        try:
            mem = int(float(cfg.get("performance_mem.custom", 4)))
        except Exception:
            mem = 4
        self.sp_cpu._set(cpu)
        self.sp_mem._set(mem)
        self.cb_root.setChecked(str(cfg.get("root_permission", "false")).lower() == "true")
        self.lb_status.setText("已读取实例 %d 配置" % idx)

    def _on_res_preset(self):
        data = self.cb_res.currentData()
        if data and data[0]:
            self.sp_w._set(data[0])
            self.sp_h._set(data[1])

    @staticmethod
    def _settings_args(idx, name, w, h, dpi, cpu, mem, root):
        return ["setting", "-v", str(idx),
                "-k", "player_name", "-val", name,
                "-k", "resolution_mode", "-val", "custom",
                "-k", "resolution_width.custom", "-val", str(w),
                "-k", "resolution_height.custom", "-val", str(h),
                "-k", "resolution_dpi.custom", "-val", str(dpi),
                "-k", "performance_cpu.custom", "-val", str(cpu),
                "-k", "performance_mem.custom", "-val", "%.6f" % float(mem),
                "-k", "root_permission", "-val", "true" if root else "false"]

    def _save_settings(self):
        idx = self._selected_index()
        if idx is None:
            return
        w, h = self.sp_w.value(), self.sp_h.value()
        dpi = 480 if max(w, h) >= 1080 else (320 if max(w, h) >= 720 else 240)
        args = self._settings_args(idx, self.ed_name.text().strip() or "MuMu",
                                   w, h, dpi, self.sp_cpu.value(), self.sp_mem.value(),
                                   self.cb_root.isChecked())
        self._mgr(args, timeout=30)
        self.lb_status.setText("已保存实例 %d 设置（重启实例后生效）" % idx)
        self._load_list()

    def _start_selected(self):
        idx = self._selected_index()
        if idx is None:
            QMessageBox.information(self, "模拟器实例", "请先在列表中选择一个实例")
            return
        row = self.rows[self.table.currentRow()]
        port = row.get("adb_port") or (16384 + 32 * idx)
        self.lb_status.setText("正在启动实例 %d …" % idx)
        serial = "127.0.0.1:%d" % int(port)
        # 直接起实例播放器进程（不走 mumu-cli：异常实例会让 CLI 卡死，且 CLI
        # 启动有时只起后台 VM、不出窗口）
        try:
            from ..core import mumusdk
            ok, serial, _i = mumusdk.launch_instance(serial)
            if not ok:
                self.lb_status.setText("启动实例 %d 失败：找不到播放器或实例" % idx)
                return
        except Exception as e:
            self.lb_status.setText("启动实例 %d 失败：%s" % (idx, e))
            return
        try:
            self.on_start(serial)
        except Exception:
            pass
        self.accept()

    def _create_instance(self, recommended=False):
        """recommended=True：一键按推荐配置创建（1080×1920 / 4 核 4G / 开 Root）。"""
        if recommended:
            name = "小鸡-%d" % (len(self.rows) + 1)
        else:
            name, ok = QInputDialog.getText(self, "新建实例", "实例名称：",
                                            text="MuMu-%d" % (len(self.rows) + 1))
            if not ok or not name.strip():
                return
            name = name.strip()
        idx = self._find_free_index()
        if idx is None:
            self.lb_status.setText("找不到可用的实例索引（0~63 已满或无法读取实例列表）")
            return
        self._focus_index = idx
        self.btn_create.setEnabled(False)
        self.btn_quick.setEnabled(False)
        self.lb_status.setText(
            ("正在按推荐配置创建实例 %d（1080×1920 / 4 核 4G / Root）…" if recommended
             else "正在创建实例 %d（首次较慢）…") % idx)

        def job():
            self._mgr(["create", "-v", str(idx)], timeout=300)
            exists = False
            for _ in range(90):
                out = self._mgr(["info", "-v", str(idx)], timeout=15)
                if out.strip() and '"index"' in out:
                    exists = True
                    break
                time.sleep(2)
            if exists:
                self._mgr(self._settings_args(idx, name, 1080, 1920, 480, 4, 4, True),
                          timeout=30)
                self.created.emit("实例 %d「%s」已创建（1080×1920 / 4 核 4G / Root）"
                                  % (idx, name))
            else:
                self.created.emit("实例 %d 创建失败：请检查 MuMu 多开器状态与磁盘空间%s"
                                  % (idx, ("（%s）" % self._last_error) if self._last_error else ""))

        threading.Thread(target=job, daemon=True).start()

    def _on_created(self, msg):
        self.btn_create.setEnabled(True)
        self.btn_quick.setEnabled(True)
        self.lb_status.setText(msg)
        self._load_list()

# -*- coding: utf-8 -*-
"""全局深色调色板：修复 QSpinBox/QComboBox 等原生控件内部文字偏黑。"""


def apply_theme(app):
    from PySide6.QtGui import QColor, QPalette
    app.setStyle("Fusion")
    pal = QPalette()
    pal.setColor(QPalette.Window, QColor("#141726"))
    pal.setColor(QPalette.WindowText, QColor("#EAECF5"))
    pal.setColor(QPalette.Base, QColor("#10121A"))
    pal.setColor(QPalette.AlternateBase, QColor("#1B1D2A"))
    pal.setColor(QPalette.Text, QColor("#EAECF5"))
    pal.setColor(QPalette.Button, QColor("#2A2D3E"))
    pal.setColor(QPalette.ButtonText, QColor("#EAECF5"))
    pal.setColor(QPalette.ToolTipBase, QColor("#1B1D2A"))
    pal.setColor(QPalette.ToolTipText, QColor("#EAECF5"))
    pal.setColor(QPalette.Highlight, QColor("#6E64FF"))
    pal.setColor(QPalette.HighlightedText, QColor("#FFFFFF"))
    pal.setColor(QPalette.PlaceholderText, QColor("#8A91A8"))
    app.setPalette(pal)

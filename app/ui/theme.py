# -*- coding: utf-8 -*-
"""全局深色调色板：修复 QSpinBox/QComboBox 等原生控件内部文字偏黑。

2026-12-24：用户要求界面「更精美灵动」，调色板补全 Disabled 状态色，
整体沿用深蓝紫玻璃拟态，强调色 #7A6BFF → #5B8CFF 渐变，状态绿 #6FE0A8 / 警示红 #E06B6B。
"""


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
    pal.setColor(QPalette.Link, QColor("#8B7CFF"))
    # 禁用态：统一灰底灰字基调
    pal.setColor(QPalette.Disabled, QPalette.WindowText, QColor("#7C8299"))
    pal.setColor(QPalette.Disabled, QPalette.Text, QColor("#7C8299"))
    pal.setColor(QPalette.Disabled, QPalette.ButtonText, QColor("#7C8299"))
    pal.setColor(QPalette.Disabled, QPalette.Button, QColor("#1E2130"))
    pal.setColor(QPalette.Disabled, QPalette.Base, QColor("#0D0F17"))
    app.setPalette(pal)

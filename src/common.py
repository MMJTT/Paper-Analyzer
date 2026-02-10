#!/usr/bin/env python3
"""
公共模块 - Paper Analyzer 共享工具函数与常量

提供：
- 路径常量（PROJECT_ROOT、LIST_FILE、ANALYSIS_DIR 等）
- ccswitch 环境变量加载
- JSON 原子读写
- 统一 logging 配置
"""

import json
import logging
import os
import sys
from pathlib import Path
from typing import Any, Optional


# ─── 路径常量 ───────────────────────────────────────────────────────────
# 项目根目录（src/ 的上一级）
PROJECT_ROOT = Path(__file__).resolve().parent.parent

LIST_FILE = PROJECT_ROOT / "list.txt"
TEMPLATE_FILE = PROJECT_ROOT / "templates" / "template.txt"
ANALYSIS_DIR = PROJECT_ROOT / "analysis"
DOWNLOADS_DIR = PROJECT_ROOT / "downloads"
DEFAULT_STATE_FILE = ANALYSIS_DIR / "run_state.json"
DEFAULT_CONFIG_FILE = PROJECT_ROOT / "config.json"
CACHE_FILE = ANALYSIS_DIR / ".summary_cache.json"
OUTPUT_FILE = ANALYSIS_DIR / "paper_summary.md"


# ─── Logging ────────────────────────────────────────────────────────────

class _EmojiFormatter(logging.Formatter):
    """带 emoji 前缀的日志格式化器，兼容原有 print 风格"""

    LEVEL_EMOJI = {
        logging.DEBUG: "🔍",
        logging.INFO: "ℹ️ ",
        logging.WARNING: "⚠️ ",
        logging.ERROR: "❌",
        logging.CRITICAL: "🔥",
    }

    def format(self, record: logging.LogRecord) -> str:
        emoji = self.LEVEL_EMOJI.get(record.levelno, "")
        record.emoji = emoji
        return super().format(record)


def get_logger(name: str, level: int = logging.INFO) -> logging.Logger:
    """获取统一风格的 logger

    Args:
        name: logger 名称（通常传 __name__）
        level: 日志级别，默认 INFO

    Returns:
        配置好的 Logger 实例
    """
    logger = logging.getLogger(name)

    # 避免重复添加 handler
    if logger.handlers:
        return logger

    logger.setLevel(level)

    handler = logging.StreamHandler(sys.stderr)
    handler.setLevel(level)
    formatter = _EmojiFormatter(
        fmt="%(asctime)s %(emoji)s %(message)s",
        datefmt="%H:%M:%S",
    )
    handler.setFormatter(formatter)
    logger.addHandler(handler)

    return logger


# ─── 环境变量 ────────────────────────────────────────────────────────────

def setup_ccswitch_env() -> dict:
    """从 ccswitch 配置（~/.claude/settings.json）加载环境变量

    只设置当前进程中尚未存在的环境变量（不覆盖已有值）。

    Returns:
        从配置文件中读取的 env 字典
    """
    settings_path = Path.home() / ".claude" / "settings.json"
    if not settings_path.exists():
        return {}

    try:
        env = load_json(settings_path).get("env", {})
        for key, value in env.items():
            if key not in os.environ:
                os.environ[key] = value
        return env
    except Exception as e:
        logger = get_logger(__name__)
        logger.warning("无法读取 ccswitch 配置: %s", e)
        return {}


# ─── JSON 读写 ───────────────────────────────────────────────────────────

def load_json(file_path: Path, default: Any = None) -> Any:
    """安全读取 JSON 文件

    Args:
        file_path: JSON 文件路径
        default: 文件不存在或解析失败时的返回值（默认 None）

    Returns:
        解析后的 Python 对象，或 default
    """
    if default is None:
        default = {}

    if not file_path.exists():
        return default

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError) as e:
        logger = get_logger(__name__)
        logger.warning("无法读取 JSON 文件 %s: %s", file_path, e)
        return default


def save_json_atomic(file_path: Path, data: Any) -> None:
    """原子写入 JSON 文件（先写临时文件，再 rename）

    Args:
        file_path: 目标文件路径
        data: 要序列化的 Python 对象
    """
    file_path.parent.mkdir(parents=True, exist_ok=True)
    temp_file = file_path.with_suffix(".tmp")
    with open(temp_file, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    temp_file.replace(file_path)

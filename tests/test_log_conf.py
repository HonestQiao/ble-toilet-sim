"""日志配置单测：控制台/文件双输出、级别、目录创建。"""

from __future__ import annotations

import logging
from pathlib import Path

from toilet_sim import log_conf


def _reset():
    root = logging.getLogger()
    root.handlers.clear()
    root.setLevel(logging.WARNING)


def test_file_output_created(tmp_path):
    _reset()
    try:
        log_conf.setup_logging(verbose=False, log_dir=str(tmp_path), to_file=True)
        logging.getLogger("test").info("hello-log")
        for handler in logging.getLogger().handlers:
            handler.flush()
        content = (Path(tmp_path) / log_conf.LOG_FILE).read_text(encoding="utf-8")
        assert "hello-log" in content
        assert logging.getLogger().level == logging.INFO
    finally:
        _reset()


def test_no_file_does_not_create_dir(tmp_path):
    _reset()
    target = tmp_path / "logs-should-not-exist"
    try:
        log_conf.setup_logging(verbose=True, log_dir=str(target), to_file=False)
        assert not target.exists()
        assert logging.getLogger().level == logging.DEBUG
    finally:
        _reset()


def test_verbose_sets_debug_and_noise_suppressed(tmp_path):
    _reset()
    try:
        log_conf.setup_logging(verbose=True, log_dir=str(tmp_path), to_file=False)
        assert logging.getLogger("bless.backends").level == logging.WARNING
        assert logging.getLogger("aiohttp.access").level == logging.WARNING
    finally:
        _reset()

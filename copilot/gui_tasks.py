"""后台任务完成后，在仍然打开的 Tk 控件上显示结果。"""

from __future__ import annotations

from concurrent.futures import Future
from threading import Thread
from typing import Callable, TypeVar

T = TypeVar("T")


def when_ready(widget, result: Future[T], done: Callable[[T], None]) -> None:
    """只在等待期间轮询。关闭窗口时撤销定时器，工作线程不调用 Tk。"""
    def poll() -> None:
        nonlocal timer
        if not result.done():
            timer = widget.after(80, poll)
            return
        widget.unbind("<Destroy>", binding)
        done(result.result())

    timer = widget.after(50, poll)
    binding = widget.bind("<Destroy>", lambda _: widget.after_cancel(timer), add="+")


def run_setting_task(button, work: Callable[[], T], done: Callable[[T | None, str | None], None]) -> None:
    """同一按钮的任务不能重复启动，成功和异常都要恢复按钮。"""
    if button.instate(["disabled"]):
        return
    button.state(["disabled"])
    result = Future()

    def run() -> None:
        try:
            value = work()
        except Exception as exc:
            result.set_result((None, str(exc)))
        else:
            result.set_result((value, None))

    def receive(outcome) -> None:
        button.state(["!disabled"])
        done(*outcome)

    Thread(target=run, daemon=True).start()
    when_ready(button, result, receive)

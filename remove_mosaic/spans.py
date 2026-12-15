"""片段和窗的数据结构，以及切窗的纯计算。"""

from __future__ import annotations

SPAN_TYPE = "MOSAIC_SPANS"
WINDOW_TYPE = "MOSAIC_WINDOWS"

# 比一组 H3 latent（4 帧）还短的尾巴并进上一窗
_TAIL_FRAMES = 4


class MosaicSeq:
    """一组 {start, count, masks}。片段和窗用同一个结构，ComfyUI 类型分开。"""

    def __init__(self, items: list[dict]):
        self.items = items

    def __len__(self) -> int:
        return len(self.items)


def active_spans(flags: list[bool]) -> list[tuple[int, int]]:
    """连续为真的帧收成 (start, count)。中间空一帧就拆成两段。"""
    spans: list[tuple[int, int]] = []
    i = 0
    n = len(flags)
    while i < n:
        if not flags[i]:
            i += 1
            continue
        j = i + 1
        while j < n and flags[j]:
            j += 1
        spans.append((i, j - i))
        i = j
    return spans


def plan_windows(count: int, window: int, overlap: int, merge_tail: bool) -> list[tuple[int, int]]:
    """把一段切成窗，返回段内的 (start, count)。

    短于窗长时只有一窗。更长时按窗长滑动，步长是窗长减重叠。
    最后剩下的帧并进结尾那一窗；短尾开关打开且尾巴不足一组 latent 时，
    不再多开一窗，只把上一窗延长到段尾。
    """
    if count < 0 or window < 1:
        raise ValueError(f"帧数和窗长必须为正，得到帧数 {count}、窗长 {window}")
    if overlap < 0 or overlap >= window:
        raise ValueError(f"重叠必须大于等于 0 且小于窗长，得到重叠 {overlap}、窗长 {window}")
    if count == 0:
        return []
    if count <= window:
        return [(0, count)]

    hop = window - overlap
    spans: list[tuple[int, int]] = []
    start = 0
    while start + window <= count:
        spans.append((start, window))
        start += hop
    tail = count - (spans[-1][0] + spans[-1][1])
    if tail <= 0:
        return spans
    if merge_tail and tail < _TAIL_FRAMES:
        origin = spans[-1][0]
        spans[-1] = (origin, count - origin)
        return spans
    last_start = count - window
    if last_start <= spans[-1][0]:
        origin = spans[-1][0]
        spans[-1] = (origin, count - origin)
    else:
        spans.append((last_start, window))
    return spans


def require_index(index: int, total: int, kind: str) -> None:
    if total <= 0:
        raise ValueError(f"{kind}是 0，没有可以取的项")
    if index < 0 or index >= total:
        raise ValueError(f"序号 {index} 超出范围，{kind}是 {total}，有效序号是 0 到 {total - 1}")

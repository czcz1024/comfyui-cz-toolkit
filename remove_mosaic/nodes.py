"""五个去马赛克节点：检测、遮罩成片段、取片段、切窗、取窗。"""

from __future__ import annotations

import torch

from .engines import MODELS, MosaicDetector, recommended_threshold, resolve_weights
from .spans import (
    SPAN_TYPE,
    WINDOW_TYPE,
    MosaicSeq,
    active_spans,
    plan_windows,
    require_index,
)

CATEGORY = "cz-removeMosaic"
_SENSITIVITY = {"高": 0.8, "标准": 1.0, "低": 1.4}
_DETECTORS: dict[tuple, MosaicDetector] = {}


def _score_threshold(model: str, follow: bool, manual: float, sensitivity: str, height: int, width: int, low_res: bool) -> float:
    if low_res and min(height, width) < 720:
        base = 0.20
    elif follow:
        base = recommended_threshold(model)
    else:
        base = float(manual)
    return base * _SENSITIVITY[sensitivity]


def _detector(model: str, weights: str) -> MosaicDetector:
    path = resolve_weights(model, weights)
    key = (str(path), path.stat().st_mtime_ns, MODELS[model]["resolution"])
    cached = _DETECTORS.get(key)
    if cached is None:
        cached = MosaicDetector(path, MODELS[model]["resolution"])
        _DETECTORS[key] = cached
    return cached


def _preview(images: torch.Tensor, masks: torch.Tensor) -> torch.Tensor:
    red = masks.to(dtype=images.dtype).unsqueeze(-1)
    tint = images.new_tensor((1.0, 0.2, 0.15))
    return images * (1.0 - 0.5 * red) + tint * (0.5 * red)


def _mask_batch(masks: torch.Tensor) -> torch.Tensor:
    if masks.ndim == 4 and masks.shape[1] == 1:
        return masks[:, 0]
    if masks.ndim == 4 and masks.shape[-1] == 1:
        return masks[..., 0]
    return masks


def _spans_from_masks(masks: torch.Tensor) -> MosaicSeq:
    masks = _mask_batch(masks)
    if masks.ndim != 3 or masks.shape[0] == 0:
        raise ValueError(f"遮罩须是一整段视频的逐帧遮罩，得到 {tuple(masks.shape)}")
    flags = [bool((masks[i] > 0).any()) for i in range(masks.shape[0])]
    items = []
    for start, count in active_spans(flags):
        items.append({"start": start, "count": count, "masks": masks[start : start + count].clone()})
    return MosaicSeq(items)


def _slice(image: torch.Tensor, masks: torch.Tensor, start: int, count: int):
    masks = _mask_batch(masks)
    if image.ndim != 4:
        raise ValueError(f"画面须是一批帧，得到 {tuple(image.shape)}")
    if masks.ndim != 3:
        raise ValueError(f"遮罩须是一批帧，得到 {tuple(masks.shape)}")
    if image.shape[0] < start + count:
        raise ValueError(
            f"要从第 {start} 帧取 {count} 帧，画面只有 {image.shape[0]} 帧"
        )
    frames = image[start : start + count].clone()
    frame_masks = masks.to(device=frames.device, dtype=frames.dtype)
    if frame_masks.shape[0] != count:
        raise ValueError(f"遮罩有 {frame_masks.shape[0]} 帧，这一项的帧数是 {count}")
    if frame_masks.shape[1:] != frames.shape[1:3]:
        raise ValueError(
            f"遮罩尺寸 {tuple(frame_masks.shape[1:])} 和画面 {tuple(frames.shape[1:3])} 不一致"
        )
    return frames, frame_masks.clone()


class DetectMosaic:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "image": ("IMAGE", {"tooltip": "整段视频的画面。"}),
                "model": (list(MODELS), {"default": "kukkiri 修复检测", "tooltip": "Jasna 三套和 kukkiri 两套都能选。去马赛克用 kukkiri 修复检测。"}),
                "weights": ("STRING", {"default": "", "tooltip": "空着就到 models/remove_mosaic 里按模型名找。目录可在 extra_model_paths.yaml 里用 remove_mosaic 改，大小写不限。Jasna 填 .onnx，kukkiri 填 .safetensors。"}),
                "follow_threshold": ("BOOLEAN", {"default": True, "tooltip": "打开时用该模型的推荐置信度。关掉后用手填的置信度。"}),
                "threshold": ("FLOAT", {"default": 0.35, "min": 0.0, "max": 1.0, "step": 0.01, "tooltip": "只在关掉「跟随模型推荐阈值」后生效。"}),
                "sensitivity": (list(_SENSITIVITY), {"default": "标准", "tooltip": "乘在置信度上。高 0.8，标准 1.0，低 1.4。"}),
                "low_resolution": ("BOOLEAN", {"default": True, "tooltip": "短边小于 720 时，置信度改用 0.20，再乘灵敏度。"}),
            }
        }

    RETURN_TYPES = (SPAN_TYPE, "INT", "IMAGE")
    RETURN_NAMES = ("片段", "片段数", "预览")
    FUNCTION = "detect"
    CATEGORY = CATEGORY
    DESCRIPTION = "检测马赛克，把连续需要处理的帧收成片段数组。没有马赛克的帧不进数组。"

    def detect(self, image, model, weights, follow_threshold, threshold, sensitivity, low_resolution):
        if image.ndim != 4 or image.shape[0] == 0:
            raise ValueError("画面是空的")
        height, width = int(image.shape[1]), int(image.shape[2])
        score = _score_threshold(model, follow_threshold, threshold, sensitivity, height, width, low_resolution)
        masks = _detector(model, weights).masks(image, score)
        spans = _spans_from_masks(masks)
        return (spans, len(spans), _preview(image, masks))


class MaskToSpans:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "mask": ("MASK", {"tooltip": "和整段视频逐帧对齐，空帧也要留在里面。没有马赛克的帧是空遮罩。同一帧的多块区域先画在这一张上。"}),
            }
        }

    RETURN_TYPES = (SPAN_TYPE, "INT")
    RETURN_NAMES = ("片段", "片段数")
    FUNCTION = "collect"
    CATEGORY = CATEGORY
    DESCRIPTION = "把别的检测模型给出的逐帧遮罩收成片段数组。不跑检测。"

    def collect(self, mask):
        spans = _spans_from_masks(mask)
        return (spans, len(spans))


class PickSpan:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "image": ("IMAGE", {"tooltip": "原视频。用片段里的 start 和 count 从这里切。"}),
                "spans": (SPAN_TYPE, {"tooltip": "马赛克检测或遮罩成片段输出的片段数组。"}),
                "index": ("INT", {"default": 0, "min": 0, "max": 1_000_000, "tooltip": "外层循环的 index。从 0 起。"}),
            }
        }

    RETURN_TYPES = ("IMAGE", "MASK", "INT", "INT")
    RETURN_NAMES = ("段画面", "段遮罩", "段起点", "段帧数")
    FUNCTION = "pick"
    CATEGORY = CATEGORY
    DESCRIPTION = "按序号抽出片段数组里的一项。这一项多长就多长，不在这里切窗。"

    def pick(self, image, spans, index):
        if not isinstance(spans, MosaicSeq):
            raise ValueError("片段输入须接马赛克检测或遮罩成片段的片段输出")
        require_index(int(index), len(spans), "片段数")
        item = spans.items[int(index)]
        frames, masks = _slice(image, item["masks"], item["start"], item["count"])
        return (frames, masks, int(item["start"]), int(item["count"]))


class CutWindows:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "frames": ("IMAGE", {"tooltip": "取片段输出的段画面，用来核对帧数。"}),
                "masks": ("MASK", {"tooltip": "取片段输出的段遮罩。"}),
                "start": ("INT", {"default": 0, "min": 0, "max": 10_000_000, "forceInput": True, "tooltip": "这一段在原片里的起始帧。"}),
                "count": ("INT", {"default": 1, "min": 0, "max": 10_000_000, "forceInput": True, "tooltip": "这一段的帧数。"}),
                "window": ("INT", {"default": 81, "min": 5, "max": 2000, "tooltip": "一次生成的帧数，必须是 4n+1。81 是 4×20+1。15 秒、24fps 大约填 361。"}),
                "overlap": ("INT", {"default": 16, "min": 0, "max": 1999, "tooltip": "相邻两窗重叠的帧数，用来接缝。必须小于窗长。"}),
                "merge_tail": ("BOOLEAN", {"default": True, "tooltip": "最后剩下的帧不足 4 帧时，并进上一窗，不单独成为一项。"}),
            }
        }

    RETURN_TYPES = (WINDOW_TYPE, "INT")
    RETURN_NAMES = ("窗数组", "窗数")
    FUNCTION = "cut"
    CATEGORY = CATEGORY
    DESCRIPTION = "把一段切成窗数组。每一项的 start 是原片帧号。短于窗长时数组里只有一项。"

    def cut(self, frames, masks, start, count, window, overlap, merge_tail):
        count = int(count)
        window = int(window)
        masks = _mask_batch(masks)
        if (window - 1) % 4 != 0:
            raise ValueError(f"窗长 {window} 不是 4n+1。H3 要用 5、9、81、361 这种长度")
        frame_count = int(frames.shape[0]) if frames.ndim == 4 else -1
        mask_count = int(masks.shape[0]) if masks.ndim == 3 else -1
        if frame_count != count or mask_count != count:
            raise ValueError(
                f"段画面有 {frame_count} 帧，段遮罩有 {mask_count} 帧，段帧数是 {count}，三者要一致"
            )
        if tuple(masks.shape[1:]) != tuple(frames.shape[1:3]):
            raise ValueError(
                f"段遮罩尺寸 {tuple(masks.shape[1:])} 和段画面 {tuple(frames.shape[1:3])} 不一致"
            )
        local = plan_windows(count, window, int(overlap), bool(merge_tail))
        items = []
        for offset, length in local:
            items.append({
                "start": int(start) + offset,
                "count": length,
                "masks": masks[offset : offset + length].contiguous(),
            })
        return (MosaicSeq(items), len(items))


class PickWindow:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "image": ("IMAGE", {"tooltip": "当前成片。下一窗要从已经写回的成片上切，不要每次都切原始加载视频。"}),
                "windows": (WINDOW_TYPE, {"tooltip": "切窗输出的窗数组。"}),
                "index": ("INT", {"default": 0, "min": 0, "max": 1_000_000, "tooltip": "内层循环的 index。从 0 起。"}),
            }
        }

    RETURN_TYPES = ("IMAGE", "MASK", "INT", "INT")
    RETURN_NAMES = ("窗画面", "窗遮罩", "帧起点", "帧数")
    FUNCTION = "pick"
    CATEGORY = CATEGORY
    DESCRIPTION = "按序号抽出窗数组里的一项。只接受切窗的输出。"

    def pick(self, image, windows, index):
        if not isinstance(windows, MosaicSeq):
            raise ValueError("窗数组须接切窗的窗数组输出")
        require_index(int(index), len(windows), "窗数")
        item = windows.items[int(index)]
        frames, masks = _slice(image, item["masks"], item["start"], item["count"])
        return (frames, masks, int(item["start"]), int(item["count"]))


NODE_CLASS_MAPPINGS = {
    "cz-removeMosaic-detect": DetectMosaic,
    "cz-removeMosaic-maskToSpans": MaskToSpans,
    "cz-removeMosaic-pickSpan": PickSpan,
    "cz-removeMosaic-cutWindows": CutWindows,
    "cz-removeMosaic-pickWindow": PickWindow,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "cz-removeMosaic-detect": "马赛克检测",
    "cz-removeMosaic-maskToSpans": "遮罩成片段",
    "cz-removeMosaic-pickSpan": "取片段",
    "cz-removeMosaic-cutWindows": "切窗",
    "cz-removeMosaic-pickWindow": "取窗",
}

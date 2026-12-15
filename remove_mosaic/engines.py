"""马赛克检测的两种权重：Jasna / kukkiri 的 ONNX，以及 kukkiri 的 safetensors。"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F

_IMAGENET_MEAN = (0.485, 0.456, 0.406)
_IMAGENET_STD = (0.229, 0.224, 0.225)
_FACE_LABEL = 2
_MAX_SELECT = 16

FOLDER_NAME = "remove_mosaic"
_WEIGHT_EXTENSIONS = {".onnx", ".safetensors"}

MODELS = {
    "Jasna v6": {"resolution": 576, "threshold": 0.35, "filename": "rfdetr-v6.onnx"},
    "Jasna v6-large": {"resolution": 768, "threshold": 0.40, "filename": "rfdetr-v6-large.onnx"},
    "Jasna VR": {"resolution": 768, "threshold": 0.40, "filename": "rfdetr-vr-v1.onnx"},
    "kukkiri 检测": {"resolution": None, "threshold": 0.35, "filename": "detector.safetensors"},
    "kukkiri 修复检测": {"resolution": None, "threshold": 0.35, "filename": "restore/detector.safetensors"},
}


def model_names() -> list[str]:
    return list(MODELS)


def recommended_threshold(name: str) -> float:
    return float(MODELS[name]["threshold"])


def register_weight_folder() -> None:
    """把 models/remove_mosaic 登记成 ComfyUI 模型目录。

    extra_model_paths.yaml 若已用同名（不区分大小写）登记过其它路径，这里只补上默认目录，不覆盖那些路径。
    """
    try:
        import folder_paths
    except Exception:
        return
    default_dir = _match_child(Path(folder_paths.models_dir), FOLDER_NAME)
    if default_dir is None:
        default_dir = Path(folder_paths.models_dir) / FOLDER_NAME
        try:
            default_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
    folder_paths.add_model_folder_path(FOLDER_NAME, str(default_dir), is_default=True)
    mapping = getattr(folder_paths, "folder_names_and_paths", {})
    for key in list(mapping):
        if str(key).casefold() != FOLDER_NAME.casefold():
            continue
        paths, extensions = mapping[key]
        mapping[key] = (paths, set(extensions) | set(_WEIGHT_EXTENSIONS))


def resolve_weights(name: str, explicit: str) -> Path:
    text = (explicit or "").strip()
    if text and Path(text).is_absolute():
        found = _resolve_case_path(Path(text))
        if found is None:
            raise FileNotFoundError(f"找不到权重文件：{text}")
        return found
    relative = text or MODELS[name]["filename"]
    folders = _weight_dirs()
    for base in folders:
        found = _find_in_dir(base, relative)
        if found is not None:
            return found
        # 子目录里的预设文件，也允许直接放在模型目录根下。
        if Path(relative).name.casefold() != relative.replace("\\", "/").casefold():
            found = _find_in_dir(base, Path(relative).name)
            if found is not None:
                return found
    shown = "、".join(str(path) for path in folders) or "models/remove_mosaic"
    raise FileNotFoundError(
        f"没有找到 {relative}。把文件放到 {shown}，或在权重路径里填绝对路径。"
        "自定义模型目录时，在 extra_model_paths.yaml 里增加 remove_mosaic（大小写不限）。"
    )


def _weight_dirs() -> list[Path]:
    register_weight_folder()
    found: list[Path] = []
    seen: set[str] = set()
    try:
        import folder_paths
    except Exception:
        folder_paths = None
    if folder_paths is not None:
        mapping = getattr(folder_paths, "folder_names_and_paths", {})
        for key in list(mapping):
            if str(key).casefold() != FOLDER_NAME.casefold():
                continue
            try:
                paths = folder_paths.get_folder_paths(key)
            except Exception:
                paths = mapping[key][0]
            for item in paths:
                _add_dir(found, seen, item)
        models_dir = Path(folder_paths.models_dir)
        matched = _match_child(models_dir, FOLDER_NAME)
        if matched is not None:
            _add_dir(found, seen, matched)
    if not found:
        _add_dir(found, seen, Path("models") / FOLDER_NAME)
    return found


def _add_dir(found: list[Path], seen: set[str], item) -> None:
    path = Path(item).expanduser()
    try:
        key = str(path.resolve()).casefold()
    except OSError:
        key = str(path).casefold()
    if key in seen:
        return
    seen.add(key)
    found.append(path)


def _match_child(parent: Path, name: str) -> Path | None:
    if not parent.is_dir():
        return None
    try:
        children = list(parent.iterdir())
    except OSError:
        return None
    for child in children:
        if child.is_dir() and child.name.casefold() == name.casefold():
            return child
    return None


def _find_in_dir(root: Path, relative: str) -> Path | None:
    if not root.is_dir():
        return None
    current = root
    parts = [part for part in Path(relative.replace("\\", "/")).parts if part not in {"", ".", "/"}]
    for part in parts:
        match = None
        try:
            children = list(current.iterdir())
        except OSError:
            return None
        for child in children:
            if child.name.casefold() == part.casefold():
                match = child
                break
        if match is None:
            return None
        current = match
    return current if current.is_file() else None


def _resolve_case_path(path: Path) -> Path | None:
    parts = path.parts
    if len(parts) < 2:
        return path if path.is_file() else None
    current = Path(parts[0])
    for part in parts[1:]:
        if not current.exists():
            return None
        match = None
        try:
            children = list(current.iterdir())
        except OSError:
            return None
        for child in children:
            if child.name.casefold() == part.casefold():
                match = child
                break
        if match is None:
            return None
        current = match
    return current if current.is_file() else None


class MosaicDetector:
    """按文件类型选择 ONNX 或 kukkiri 的 rfdetr 权重，对一批画面出逐帧遮罩。"""

    def __init__(self, weights: Path, resolution: int | None):
        self.weights = weights
        self.preset_resolution = resolution
        suffix = weights.suffix.lower()
        if suffix == ".onnx":
            self._kind = "onnx"
            self._session = _onnx_session(weights)
            self._resolution = _onnx_resolution(self._session, resolution)
            self._input_name = self._session.get_inputs()[0].name
            self._input_fp16 = "float16" in self._session.get_inputs()[0].type
        elif suffix == ".safetensors":
            self._kind = "kukkiri"
            self._model, self._resolution = _load_kukkiri(weights, resolution)
        else:
            raise ValueError(
                f"不认识的权重格式 {weights.suffix}。Jasna 用 .onnx，kukkiri 用 .safetensors 加同目录的 detector.json。"
            )

    def masks(self, images: torch.Tensor, threshold: float) -> torch.Tensor:
        """images: ComfyUI IMAGE，float NHWC 0~1。返回 float NHW，1 表示马赛克。"""
        if images.ndim != 4 or images.shape[-1] != 3:
            raise ValueError(f"画面须是 NHWC 三通道，得到 {tuple(images.shape)}")
        if self._kind == "onnx":
            return self._onnx_masks(images, threshold)
        return self._kukkiri_masks(images, threshold)

    def _onnx_masks(self, images: torch.Tensor, threshold: float) -> torch.Tensor:
        frames = []
        batch = _fixed_batch(self._session)
        step = batch or 4
        for start in range(0, images.shape[0], step):
            chunk = images[start : start + step]
            frames.append(self._onnx_chunk(chunk, threshold, batch))
        return torch.cat(frames, dim=0)

    def _onnx_chunk(self, images: torch.Tensor, threshold: float, fixed_batch: int | None) -> torch.Tensor:
        n, height, width = images.shape[0], images.shape[1], images.shape[2]
        blob = _preprocess(images, self._resolution, self._input_fp16)
        feed = blob
        if fixed_batch is not None and n < fixed_batch:
            pad = np.repeat(blob[:1], fixed_batch - n, axis=0)
            feed = np.concatenate([blob, pad], axis=0)
        outputs = self._session.run(None, {self._input_name: feed})
        names = [item.name for item in self._session.get_outputs()]
        boxes, logits, pred_masks = _split_outputs(dict(zip(names, outputs)))
        boxes = boxes[:n]
        logits = logits[:n]
        pred_masks = pred_masks[:n]
        return _union_from_rfdetr(
            boxes, logits, pred_masks, (height, width), threshold, images.device, images.dtype
        )

    def _kukkiri_masks(self, images: torch.Tensor, threshold: float) -> torch.Tensor:
        device, dtype = images.device, images.dtype
        out = []
        for frame in images:
            rgb = (frame.detach().clamp(0, 1).cpu().numpy() * 255.0).astype(np.uint8)
            out.append(_kukkiri_frame(self._model, rgb, threshold, frame.shape[0], frame.shape[1]))
        return torch.from_numpy(np.stack(out)).to(device=device, dtype=dtype)


def _onnx_session(path: Path):
    try:
        import onnxruntime as ort
    except ImportError as exc:
        raise RuntimeError("跑 ONNX 检测需要安装 onnxruntime 或 onnxruntime-gpu。") from exc
    providers = []
    available = ort.get_available_providers()
    if "CUDAExecutionProvider" in available:
        providers.append("CUDAExecutionProvider")
    providers.append("CPUExecutionProvider")
    return ort.InferenceSession(str(path), providers=providers)


def _onnx_resolution(session, preset: int | None) -> int:
    shape = session.get_inputs()[0].shape
    if len(shape) >= 4 and isinstance(shape[2], int) and shape[2] > 0:
        return int(shape[2])
    if preset:
        return int(preset)
    return 576


def _fixed_batch(session) -> int | None:
    batch = session.get_inputs()[0].shape[0]
    if isinstance(batch, int) and batch > 0:
        return batch
    return None


def _preprocess(images: torch.Tensor, resolution: int, fp16: bool) -> np.ndarray:
    x = images.detach().float().permute(0, 3, 1, 2).cpu()
    x = F.interpolate(x, size=(resolution, resolution), mode="bilinear", align_corners=False)
    mean = x.new_tensor(_IMAGENET_MEAN)[:, None, None]
    std = x.new_tensor(_IMAGENET_STD)[:, None, None]
    x = (x - mean) / std
    array = x.numpy()
    if fp16:
        array = array.astype(np.float16)
    return array


def _split_outputs(outputs: dict[str, np.ndarray]):
    boxes = logits = masks = None
    for name, value in outputs.items():
        if value.ndim == 4:
            masks = value
        elif value.ndim == 3 and value.shape[-1] == 4:
            boxes = value
        elif value.ndim == 3:
            logits = value
        lowered = name.lower()
        if lowered in {"dets", "pred_boxes", "boxes"}:
            boxes = value
        elif lowered in {"labels", "pred_logits", "logits"}:
            logits = value
        elif lowered in {"masks", "pred_masks"}:
            masks = value
    if boxes is None or logits is None or masks is None:
        shapes = {key: tuple(value.shape) for key, value in outputs.items()}
        raise RuntimeError(f"ONNX 输出里没找到框、类别和遮罩：{shapes}")
    return boxes, logits, masks


def _union_from_rfdetr(boxes, logits, pred_masks, frame_hw, threshold, device, dtype) -> torch.Tensor:
    boxes_t = torch.from_numpy(np.asarray(boxes, dtype=np.float32))
    logits_t = torch.from_numpy(np.asarray(logits, dtype=np.float32))
    masks_t = torch.from_numpy(np.asarray(pred_masks, dtype=np.float32))
    kept_boxes, kept_masks = _select(boxes_t, logits_t, masks_t, frame_hw, threshold)
    height, width = frame_hw
    merged = []
    for boxes_i, masks_i in zip(kept_boxes, kept_masks):
        if masks_i.numel() == 0:
            merged.append(torch.zeros(height, width))
            continue
        resized = F.interpolate(masks_i.float().unsqueeze(1), size=(height, width), mode="nearest")
        merged.append(resized.squeeze(1).amax(dim=0).clamp(0, 1))
    return torch.stack(merged).to(device=device, dtype=dtype)


def _select(pred_boxes, pred_logits, pred_masks, frame_hw, threshold):
    """与 Jasna 相同：框是归一化的 cxcywh，分数取各类 sigmoid 的最大值。"""
    batch, queries, classes = pred_logits.shape
    prob = pred_logits.sigmoid()
    k = min(_MAX_SELECT, queries * classes)
    topk_values, topk_indexes = torch.topk(prob.view(batch, -1), k, dim=1)
    topk_queries = topk_indexes // classes
    th, tw = frame_hw
    x_c, y_c, w, h = pred_boxes.unbind(-1)
    boxes = torch.stack(
        ((x_c - 0.5 * w) * tw, (y_c - 0.5 * h) * th, (x_c + 0.5 * w) * tw, (y_c + 0.5 * h) * th),
        dim=-1,
    )
    boxes = boxes.gather(1, topk_queries.unsqueeze(-1).expand(batch, k, 4))
    hm, wm = pred_masks.shape[-2], pred_masks.shape[-1]
    masks = pred_masks.gather(1, topk_queries[:, :, None, None].expand(batch, k, hm, wm)) > 0.0
    counts = (topk_values > threshold).sum(1)
    box_rows = []
    mask_rows = []
    for i in range(batch):
        n = int(counts[i])
        frame_boxes = boxes[i, :n]
        keep = (frame_boxes[:, 2] > frame_boxes[:, 0]) & (frame_boxes[:, 3] > frame_boxes[:, 1])
        box_rows.append(frame_boxes[keep])
        mask_rows.append(masks[i, :n][keep])
    return box_rows, mask_rows


def _load_kukkiri(weights: Path, resolution: int | None):
    pth = _ensure_pth(weights)
    try:
        from rfdetr import RFDETRSegMedium
    except ImportError as exc:
        raise RuntimeError(
            "kukkiri 的 safetensors 需要安装 rfdetr。ONNX 权重可以直接用，不必装这个包。"
        ) from exc
    res = _json_resolution(weights) or resolution
    kwargs = {"pretrain_weights": str(pth)}
    if res:
        kwargs["resolution"] = int(res)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = RFDETRSegMedium(device=device, **kwargs)
    return model, int(res or 576)


def _json_resolution(weights: Path) -> int | None:
    json_path = _detector_json(weights)
    if json_path is None:
        return None
    meta = json.loads(json_path.read_text(encoding="utf-8"))
    args = meta.get("args") or {}
    if not isinstance(args, dict):
        args = vars(args)
    value = args.get("resolution")
    return int(value) if value else None


def _detector_json(weights: Path) -> Path | None:
    sibling = _find_in_dir(weights.parent, weights.with_suffix(".json").name)
    if sibling is not None:
        return sibling
    return _find_in_dir(weights.parent, "detector.json")


def _ensure_pth(weights: Path) -> Path:
    json_path = _detector_json(weights)
    if json_path is None:
        raise FileNotFoundError(f"{weights} 旁边没有 detector.json，kukkiri 权重需要这个文件。")
    target = weights.with_suffix(".pth")
    if target.is_file() and target.stat().st_mtime >= weights.stat().st_mtime:
        return target
    from safetensors.torch import load_file

    meta = json.loads(json_path.read_text(encoding="utf-8"))
    torch.save({"model": load_file(str(weights)), **meta}, target)
    return target


def _kukkiri_frame(model, rgb: np.ndarray, threshold: float, height: int, width: int) -> np.ndarray:
    detections = model.predict(rgb, threshold=threshold)
    canvas = np.zeros((height, width), np.float32)
    class_ids = detections.class_id if detections.class_id is not None else [1] * len(detections.xyxy)
    raw_masks = getattr(detections, "mask", None)
    for i, ((x0, y0, x1, y1), cid) in enumerate(zip(detections.xyxy, class_ids)):
        if int(cid) == _FACE_LABEL:
            continue
        if raw_masks is not None:
            mask = np.asarray(raw_masks[i]).astype(np.float32)
            if mask.shape != (height, width):
                mask_t = torch.from_numpy(mask)[None, None]
                mask = F.interpolate(mask_t, size=(height, width), mode="nearest").numpy()[0, 0]
            canvas = np.maximum(canvas, mask)
        else:
            x0, y0 = max(0, int(x0)), max(0, int(y0))
            x1, y1 = min(width, int(x1)), min(height, int(y1))
            if x1 > x0 and y1 > y0:
                canvas[y0:y1, x0:x1] = 1.0
    return (canvas > 0.5).astype(np.float32)


register_weight_folder()

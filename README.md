# ComfyUI-CZ-Toolkit

个人对 ComfyUI 的自定义改造：本地 LLM 推理、MiniMax H3 提示词编排、文本工具节点，以及预览历史侧边栏。

详细节点说明见 **[H3节点使用说明.html](./H3节点使用说明.html)**（浏览器打开）。

---

## 安装

```bash
cd ComfyUI/custom_nodes
git clone https://github.com/czcz1024/comfyui-cz-toolkit.git ComfyUI-CZ-Toolkit
```

安装依赖（需要 GPU 版 llama-cpp-python，见下方说明）：

```bash
pip install Pillow numpy onnxruntime-gpu
```

**llama-cpp-python（GPU 版）**

PyPI 版本滞后，Qwen3 等新模型需要 JamePeng 的构建版：

1. 从 [JamePeng/llama-cpp-python Releases](https://github.com/JamePeng/llama-cpp-python/releases) 下载与你的 Python / CUDA 版本匹配的 `.whl`
2. `pip install --upgrade --force-reinstall 下载的文件.whl`

**ComfyUI 版本**

- **H3 参考素材 / 素材解包** 使用 ComfyUI V3 API（`comfy_api.latest`）+ 原生 **Autogrow**，槽位命名与官方 Ref2VA / T8 一致（`ref_image_0` …）。
- 若 ComfyUI 过旧、无 V3 API，会自动回退 Legacy 媒体节点（仅首个槽位，无 Autogrow）。
- 升级插件后请 **完全重启 ComfyUI**，并 **Ctrl+F5** 硬刷新浏览器。

本地 LLM 偶发卡死（GPU 空转、取消无效）的调查与未完成项见 **[docs/LLM-偶发卡死-开发备忘.md](./docs/LLM-偶发卡死-开发备忘.md)**。

---

## 去马赛克检测模型

`cz-removeMosaic-detect`（马赛克检测）只认 `models/remove_mosaic`。目录名不区分大小写。`extra_model_paths.yaml` 里如果已经登记过同名目录，文件放进那个目录。

默认选项是 **kukkiri 修复检测**。safetensors 必须和同名的 `detector.json` 放在一起。Jasna 用 `.onnx`，不需要 json。

| 节点里的选项 | 下载后放到 |
|---|---|
| kukkiri 检测 | `models/remove_mosaic/detector.safetensors` 和 `models/remove_mosaic/detector.json` |
| kukkiri 修复检测（默认） | `models/remove_mosaic/restore/detector.safetensors` 和 `models/remove_mosaic/restore/detector.json` |
| Jasna v6 | `models/remove_mosaic/rfdetr-v6.onnx` |
| Jasna v6-large | `models/remove_mosaic/rfdetr-v6-large.onnx` |
| Jasna VR | `models/remove_mosaic/rfdetr-vr-v1.onnx` |

kukkiri 的检测权重点这里下载，下完按上表改名。仓库页：[treehog/kukkiri](https://huggingface.co/treehog/kukkiri/tree/main/ltx-v1)。

- [kiyo-ltx-v1-detector.safetensors](https://huggingface.co/treehog/kukkiri/resolve/main/ltx-v1/kiyo-ltx-v1-detector.safetensors) → `detector.safetensors`
- [kiyo-ltx-v1-detector.json](https://huggingface.co/treehog/kukkiri/resolve/main/ltx-v1/kiyo-ltx-v1-detector.json) → `detector.json`
- [kiyo-ltx-v1-detector-restore.safetensors](https://huggingface.co/treehog/kukkiri/resolve/main/ltx-v1/kiyo-ltx-v1-detector-restore.safetensors) → `restore/detector.safetensors`
- [kiyo-ltx-v1-detector-restore.json](https://huggingface.co/treehog/kukkiri/resolve/main/ltx-v1/kiyo-ltx-v1-detector-restore.json) → `restore/detector.json`

safetensors 需要本机已安装 `rfdetr`。没有的话节点会提示改用 ONNX。

Jasna 的三个 ONNX 没有单独放在 Hugging Face 上。

- **Jasna v6-large**：[rfdetr-v6-large.onnx](https://github.com/Kruk2/jasna/releases/download/0.1/rfdetr-v6-large.onnx)
- **Jasna v6**、**Jasna VR**：随 Jasna 安装包内置，在安装目录的 `model_weights` 里，文件名就是 `rfdetr-v6.onnx`、`rfdetr-vr-v1.onnx`，复制过来即可。不要用 `.pt`，这个节点只跑 ONNX。ONNX 依赖 `onnxruntime-gpu`，已经写在 `requirements.txt` 里。不要再装 CPU 版 `onnxruntime`，两个包会抢同一个模块。

## LTX 底模和 LoRA

`wf/remove_mosaic_ltx.json` 走的是 kukkiri 现在推荐的 **kiyo-ltx-v1.1**：一份未合并的底模，加上他们自己的修复 LoRA，强度 1。

底模不是从 [Lightricks/LTX-2.5](https://huggingface.co/Lightricks/LTX-2.5) 下的那份。kukkiri 的说明写明：权重是官方 **LTX-2.5 22B distilled**，没有改过；他们只留了视频分支，再量化成 INT8，发布在自己的仓库里。官方仓库里对应的是 `ltx-2.5-22b-distilled-transformer-comfy-int8-convrot.safetensors` 和 bf16，文件不同，这条工作流不用那两份。

| 文件 | 下载 | 放到 |
|---|---|---|
| 底模 | [ltx-2.5-22b-distilled-transformer-int8.safetensors](https://huggingface.co/treehog/kukkiri/resolve/main/shared/ltx-2.5-22b-distilled/ltx-2.5-22b-distilled-transformer-int8.safetensors) | `models/diffusion_models/` |
| LoRA | [kiyo-ltx-v1.1-lora.safetensors](https://huggingface.co/treehog/kukkiri/resolve/main/ltx-v1.1/kiyo-ltx-v1.1-lora.safetensors) | `models/loras/` |
| VAE | [kiyo-ltx-v1-vae.safetensors](https://huggingface.co/treehog/kukkiri/resolve/main/ltx-v1/kiyo-ltx-v1-vae.safetensors) | `models/vae/` |

工作流里 UNET 加载、LoRA 加载、VAE 加载已经填了这三个文件名。LoRA 节点是 **LoraLoaderModelOnly**，强度 1，接在 UNET 和 ModelSamplingLTXV 之间。

kukkiri 还有一份更早的 **kiyo-ltx-v1**。那份 [transformer](https://huggingface.co/treehog/kukkiri/resolve/main/ltx-v1/kiyo-ltx-v1-transformer.safetensors) 已经把 LoRA 烘进底模。不要拿它再挂上面的 v1.1 LoRA。

这套权重沿用 LTX-2.x Community License，说明在 [NOTICE.md](https://huggingface.co/treehog/kukkiri/blob/main/shared/ltx-2.5-22b-distilled/NOTICE.md)。

---

## 节点一览

### CZ/LLM — 本地 LLM 推理

| 节点 | 类名 | 说明 |
|---|---|---|
| **LLM 模型加载器** | `LLMModelLoader` | 打包 GGUF / mmproj / LoRA 参数；不占显存，真正加载在生成节点 |
| **LLM LoRA 选择器** | `LLMLoraSelector` | 从 `models/LLM` 选择 GGUF LoRA，输出给加载器 |
| **LLM 通用生成** | `LLMGenerator` | 系统提示词 + 用户消息 → 本地推理；有图才加载 mmproj；可选加载前释放 Comfy 模型 |

### CZ/H3 — MiniMax H3 提示词与素材

| 节点 | 类名 | 说明 |
|---|---|---|
| **H3 参数包装** | `H3PromptBuilder` | 组装 H3 系统提示词 + 用户消息（模式/时长/宽高/版本），不碰模型 |
| **H3 参考素材** | `H3ReferenceMedia` | Autogrow 打包首尾帧 + Ref2VA 素材（`ref_image_0` …） |
| **H3 素材解包** | `H3MediaUnpack` | 拆回官方/T8 对应口；首尾帧固定，参考类口按实际接入动态显示 |
| **H3 提示词框（可@）** | `H3PromptBox` | `@` 插入 `<Picture N>` 等标签，带素材缩略图 |

### CZ/Text — 文本工具

| 节点 | 类名 | 说明 |
|---|---|---|
| **系统提示词选择器** | `PromptSelector` | 从 `prompts/**/*.txt` 下拉选文件，输出系统提示词 |
| **多路文本选择器** | `TextSelector` | 多路 STRING 输入，每路下拉选一行，支持合并 |
| **接收并编辑** | `ReciveAndEdit` | 接收上游文本，可手动改再输出 |

### cz-removeMosaic — 马赛克片段

| 节点 | 类名 | 说明 |
|---|---|---|
| **马赛克检测** | `cz-removeMosaic-detect` | 逐帧检测，输出连续片段数组。模型放 `models/remove_mosaic`，下载地址见上方 |
| **遮罩成片段** | `cz-removeMosaic-maskToSpans` | 把对齐整段视频的 MASK 收成同一套片段数组 |
| **取片段** | `cz-removeMosaic-pickSpan` | 按循环序号从原视频切出一段 |
| **切窗** | `cz-removeMosaic-cutWindows` | 把长片段按窗长切开 |
| **取窗** | `cz-removeMosaic-pickWindow` | 按循环序号从当前成片切出一窗 |

### 侧边栏 — 预览历史（CZ PreviewFeed）

- 监听 `executed`，收集图片 / 视频 / 音频 / 文本输出
- 缩略图网格 + 全屏查看；**跟随最新**可开关
- **Ctrl+Enter** 不被拦截；方向键翻页不影响 Canvas

---

## 推荐接线（H3 写提示词）

```
LLM LoRA 选择器 ──→ LLM 模型加载器 ──→ LLM 通用生成
                                              ↑ 系统提示词、用户消息
H3 参考素材 ──→ H3 参数包装 ──────────────────┘
         │              ↑ 可选：PromptSelector → 额外系统提示词
         ├──→ H3 提示词框（可@）── 原始视频需求
         ├──→ LLM 通用生成（多模态素材，视觉模型必接）
         └──→ H3 素材解包 ──→ 官方 / T8 Ref2VA 节点
```

**图生 / Ref2VA 要点**

- 加载器选 **视觉 GGUF + mmproj**
- `LLMGenerator` 的 **多模态素材** 与 **用户消息** 都要接，模型才能看见图
- 解包 `ref_image_0` 等与官方 `ref_image_0` **1:1 对齐**
- `@` 菜单里 `<Picture N>` 为**紧凑顺序号**（与官方 Ref2VA / T8 一致）

---

## 依赖

- ComfyUI（新版前端，支持侧边栏扩展；媒体节点需 V3 API）
- llama-cpp-python（GPU 版，见安装说明）
- Pillow、numpy、onnxruntime-gpu

---

## 参考与致谢

| 项目 | 作者 | 说明 |
|---|---|---|
| [ComfyUI-llama_Dapao](https://github.com/paolaoshi/ComfyUI-llama_Dapao) | paolaoshi (大炮) | 本地多模态 llama 推理架构来源 |
| [comfyui-minimax-h3-prompt-enhancer-T8](https://github.com/T8mars/comfyui-minimax-h3-prompt-enhancer-T8) | T8mars (贞贞/T8) | H3 提示词模板与风格预设参考 |
| [MiniMax-H3-Prompt-Rewriter-ComfyUI](https://github.com/pytraveler/MiniMax-H3-Prompt-Rewriter-ComfyUI) | pytraveler | H3 LoRA 重写节点设计参考 |
| [jasna](https://github.com/Kruk2/jasna) | Kruk2 | 去马赛克流程，以及 RF-DETR 检测权重 |
| [kukkiri](https://github.com/treehog2/kukkiri) | treehog2 | 开源的 LTX 去马赛克流程、检测权重和修复 LoRA |

---

## 许可

MIT

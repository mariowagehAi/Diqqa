<div dir="rtl">

# دِقّة

برنامج بيكبّر الصور لحد 4 أضعاف ويزوّد التفاصيل الناقصة، وبيصلّح الحتت الغلط فيها. كله على جهازك، والصور مش بتتبعت لأي مكان.

## التسطيب

1. نزّل [Diqqa-Setup.exe](https://github.com/mariowagehAi/Diqqa/releases/latest/download/Diqqa-Setup.exe) وافتحه.
2. دوس "سطّب". هو هينزّل الباقي لوحده (حوالي 7 جيجا). لو النت قطع، افتحه تاني وهيكمّل من مكانه.
3. لو ظهرت رسالة زرقا "Windows protected your PC": دوس More info وبعدها Run anyway. بتظهر عشان البرنامج مش متسجل عند مايكروسوفت.

التحديثات بعد كده بتيجي لوحدها.

## الجهاز محتاج

- ويندوز 10 أو 11 (64 بت)، ورامات 16 جيجا
- كارت NVIDIA بذاكرة 6 جيجا أو أكتر: GTX 1660 أو RTX 2060 أو أحدث، وتعريف 580 أو أحدث
- 13 جيجا فاضية، و9 كمان لو هتستخدم «صلّح غلطة»

</div>

## Licences

The source in this repository is published under the GNU AGPL-3.0. Diqqa is built on the work of others:

| Part | Licence |
|---|---|
| [PiSA-SR](https://github.com/csslc/PiSA-SR) | Apache-2.0 |
| Stable Diffusion 2.1 | CreativeML Open RAIL++-M |
| [Realistic Vision 5.1](https://huggingface.co/SG161222/Realistic_Vision_V5.1_noVAE) | CreativeML Open RAIL-M |
| [ControlNet 1.1 Tile](https://huggingface.co/lllyasviel/control_v11f1e_sd15_tile) | Open RAIL |
| [Ultralytics YOLO11](https://github.com/ultralytics/ultralytics) | AGPL-3.0 |
| [FLUX.2 klein 4B](https://huggingface.co/black-forest-labs/FLUX.2-klein-4B), [Qwen3 4B](https://huggingface.co/Qwen/Qwen3-4B) | Apache-2.0 |
| [stable-diffusion.cpp](https://github.com/leejet/stable-diffusion.cpp) | MIT |
| PyTorch, diffusers, transformers, FastAPI and others | their own, inside the `dist-info` folders |

`pisa.safetensors` is the Stable Diffusion 2.1 UNet with PiSA-SR's pixel weights merged in; `tile.safetensors` is ControlNet Tile in half precision.

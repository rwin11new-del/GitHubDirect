#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 gh_direct.ico（GitHub 深色底 + 白色闪电 = 加速）及预览图。"""
from PIL import Image, ImageDraw

S = 1024
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)

# GitHub 深色 (#24292f) 圆角方块背景
d.rounded_rectangle([24, 24, S - 24, S - 24], radius=190,
                    fill=(36, 41, 47, 255))

# 白色闪电
bolt = [(594, 96), (330, 578), (482, 578), (412, 930), (700, 428), (548, 428)]
d.polygon(bolt, fill=(255, 255, 255, 255))

img.save("gh_direct.ico",
         sizes=[(16, 16), (24, 24), (32, 32), (48, 48),
                (64, 64), (128, 128), (256, 256)])
img.resize((256, 256), Image.LANCZOS).save("icon_preview.png")
print("OK: gh_direct.ico + icon_preview.png")
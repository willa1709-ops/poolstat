"""Generate the launcher icons in the Pages staging directory."""
import math
from pathlib import Path
import sys
from PIL import Image, ImageDraw

icon = Image.new("RGB", (1024, 1024), "#142e43")
draw = ImageDraw.Draw(icon)
draw.ellipse((560, 186, 738, 364), fill="#ffcc72")
draw.line([(222, 408), (386, 263), (550, 418), (386, 522)], width=78, fill="white", joint="curve")
for y in (576, 736):
    points = [(x, y + round(38 * math.sin((x - 128) * math.pi / 192))) for x in range(128, 897)]
    draw.line(points, fill="#51e1ca", width=56)
for size in (192, 512):
    icon.resize((size, size), Image.Resampling.LANCZOS).save(Path(sys.argv[1]) / f'icon-{size}.png')

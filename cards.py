from PIL import Image, ImageDraw, ImageFont, ImageOps


def card(path, title, scene, index, total, style, photo=None, lesson=False):
    dark = style == "night"
    bg, ink, accent = (
        ("#101b32", "#fff8ed", "#65edca") if dark else ("#faf4e6", "#162f33", "#c63b20")
    )
    im = Image.new("RGB", (1080, 1920), bg)
    d = ImageDraw.Draw(im)

    def label(x, y, text, size, color=ink, bold=True):
        font = ImageFont.truetype(
            "C:/Windows/Fonts/msyh" + ("bd" if bold else "") + ".ttc", size
        )
        d.text((x, y), text, font=font, fill=color, anchor="lt")

    label(78, 110, "FRAME   /   画面笔记", 36, accent)
    label(836, 110, f"{index + 1:02}  /  {total:02}", 35)
    d.line((78, 186, 1002, 186), ink, 3)
    label(78, 246, title, min(51, 910 // len(title)), ink, False)
    h = scene["heading"]
    label(70, 358, h, min(106, 920 // len(h)), accent)
    box = (78, 558, 1002, 1314)
    if photo:
        with Image.open(photo) as src:
            im.paste(
                ImageOps.fit(ImageOps.exif_transpose(src).convert("RGB"), (924, 756)),
                box[:2],
            )
    elif not lesson:
        d.rectangle(box, fill=ink)
        label(132, 625, f"NO. {index + 1:02}", 64, bg)
        for j, word in enumerate(scene.get("keywords", [])[:3] or [h]):
            label(132, 823 + j * 133, str(word)[:11], 72, bg)
        d.line((132, 774, 948, 774), bg, 3)
    else:
        # Layered landscape for the composition lesson
        art = Image.new("RGB", (924, 756), "#314c77" if dark else "#ffce91")
        a = ImageDraw.Draw(art)
        x, y = [(460, 310), (616, 252), (308, 252), (681, 220), (575, 260), (308, 252)][
            index % 6
        ]
        a.ellipse(
            (x - 105, y - 105, x + 105, y + 105), "#fff1ca" if dark else "#fa582c"
        )
        a.polygon(
            [
                (0, 455),
                (237, 321),
                (510, 475),
                (794, 345),
                (924, 407),
                (924, 756),
                (0, 756),
            ],
            "#618a91",
        )
        a.rectangle((0, 504, 924, 756), "#96cac3")
        for i in range(10):
            w = 95 - i * 7
            a.line((x - w, 525 + i * 17, x + w, 525 + i * 17), "#fff2cf", 5)
        a.polygon([(0, 425), (335, 593), (472, 756), (0, 756)], "#205058")
        a.polygon([(924, 468), (708, 608), (620, 756), (924, 756)], "#12343d")
        if index % 6 in (1, 2, 5):
            for p in (1, 2):
                a.line((308 * p, 0, 308 * p, 756), "white", 3)
                a.line((0, 252 * p, 924, 252 * p), "white", 3)
            a.ellipse((x - 24, y - 24, x + 24, y + 24), outline="white", width=5)
        im.paste(art, box[:2])
    label(80, 1388, "●   " + ("FIELD NOTES" if photo else "VISUAL NOTES"), 29, accent)
    for j in range(total):
        step = 924 / total
        d.rectangle(
            (78 + j * step, 1774, 78 + (j + 1) * step - 10, 1784),
            accent if j <= index else "#72888b",
        )
    im.save(path, quality=95)

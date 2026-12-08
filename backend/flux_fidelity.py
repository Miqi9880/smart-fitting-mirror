"""Keep identity pixels and suppress source-garment details in FLUX references."""

from PIL import Image, ImageChops, ImageDraw, ImageFilter


_BOTTOM_LABELS = {"pants", "skirt"}
_GARMENT_LABELS = {
    "upper_body": {"top"},
    "lower_body": _BOTTOM_LABELS,
    "shorts": _BOTTOM_LABELS,
    "skirt": _BOTTOM_LABELS,
    "dress": {"top", "dress", *_BOTTOM_LABELS},
}
_PROTECTED_LABELS = {"face", "glasses", "hands"}
ACCESSORY_LABELS = {"headwear": "hat", "belt": "belt", "earrings": "jewelry"}


class PersonParser:
    def __init__(self, weights, device):
        import torch
        from transformers import AutoImageProcessor, AutoModelForSemanticSegmentation

        self.torch = torch
        self.device = device
        self.processor = AutoImageProcessor.from_pretrained(weights, local_files_only=True, use_fast=False)
        self.model = AutoModelForSemanticSegmentation.from_pretrained(weights, local_files_only=True).to(device).eval()
        self.labels = self.model.config.id2label
        expected = _PROTECTED_LABELS | set().union(*_GARMENT_LABELS.values())
        if not expected.issubset(self.labels.values()):
            raise ValueError("Unexpected labels in the person parsing checkpoint")

    def __call__(self, person: Image.Image) -> Image.Image:
        inputs = self.processor(images=person, return_tensors="pt").to(self.device)
        with self.torch.inference_mode():
            outputs = self.model(**inputs)
            segmentation, = self.processor.post_process_semantic_segmentation(
                outputs, target_sizes=[(person.height, person.width)]
            )
        return Image.fromarray(segmentation.to("cpu", dtype=self.torch.uint8).numpy())


def _mask(segmentation: Image.Image, labels: dict[int, str], names: set[str]) -> Image.Image:
    return segmentation.point([255 if labels.get(index) in names else 0 for index in range(256)])


def protected_identity(segmentation: Image.Image, labels: dict[int, str]) -> Image.Image:
    with _mask(segmentation, labels, _PROTECTED_LABELS) as core:
        with core.filter(ImageFilter.GaussianBlur(2)) as edge:
            return ImageChops.lighter(core, edge)


def clothing_area(segmentation: Image.Image, labels: dict[int, str], kinds) -> Image.Image:
    names = set().union(*(_GARMENT_LABELS.get(kind, ()) for kind in kinds))
    return _mask(segmentation, labels, names)


def accessory_region(segmentation: Image.Image, labels: dict[int, str], kind: str, *,
                     include_covered_waist: bool = True) -> Image.Image:
    """Bound an accessory edit to its anatomical location, even if parsing misses the item."""
    region = Image.new("L", segmentation.size)
    draw = ImageDraw.Draw(region)
    if kind == "belt":
        with (_mask(segmentation, labels, _BOTTOM_LABELS) as lower,
              _mask(segmentation, labels, {"top"}) as top,
              _mask(segmentation, labels, {"dress"}) as dress):
            lower_box, top_box, dress_box = lower.getbbox(), top.getbbox(), dress.getbbox()
            # Dark dress hems may be partially mislabeled as trousers.
            use_dress = dress_box is not None and dress.histogram()[255] > lower.histogram()[255]
        if use_dress:
            lower_box = None
        if lower_box is not None:
            x0, y0, x1, y1 = lower_box
            waist_y = y0
        elif dress_box is not None:
            x0, y0, x1, y1 = dress_box
            waist_y = y0 + round((y1 - y0) * 0.40)
        else:
            return region
        pad_x = max(3, (x1 - x0) // 12) if include_covered_waist else 0
        pad_y = max(6, (y1 - y0) // 11)
        band_top = waist_y - pad_y
        if include_covered_waist and lower_box is not None and top_box is not None:
            # A loose top can cover the waistband. Include the waist above its visible hem.
            band_top = min(waist_y - max(pad_y, (y1 - y0) // 5),
                           top_box[1] + round((top_box[3] - top_box[1]) * 0.54))
        draw.rectangle((x0 - pad_x, band_top, x1 + pad_x, waist_y + pad_y), fill=255)
        return region
    with _mask(segmentation, labels, {"face"}) as face:
        bounds = face.getbbox()
    if bounds is None:
        return region
    x0, y0, x1, y1 = bounds
    width, height = x1 - x0, y1 - y0
    if kind == "headwear":
        draw.rectangle((x0 - width, y0 - round(1.5 * height), x1 + width, y0 + height // 2), fill=255)
    elif kind == "earrings":
        side = max(3, width // 3)
        top, bottom = y0 + height // 3, y1 + height // 2
        for x in (x0, x1):
            draw.rectangle((x - side, top, x + side, bottom), fill=255)
    return region


def accessory_area(segmentation: Image.Image, labels: dict[int, str], kind: str, region: Image.Image) -> Image.Image:
    with _mask(segmentation, labels, {ACCESSORY_LABELS[kind]}) as detected:
        return ImageChops.multiply(detected, region)


def hat_forehead_overlap(segmentation: Image.Image, labels: dict[int, str], hat: Image.Image) -> Image.Image:
    """Let a detected brim cover the upper forehead while keeping the eyes and face intact."""
    with _mask(segmentation, labels, {"face"}) as face, Image.new("L", segmentation.size) as forehead:
        bounds = face.getbbox()
        if bounds is None:
            return forehead.copy()
        x0, y0, x1, y1 = bounds
        ImageDraw.Draw(forehead).rectangle((x0, y0, x1 - 1, y0 + round((y1 - y0) * 0.34)), fill=255)
        with hat.filter(ImageFilter.MaxFilter(3)) as edge:
            return ImageChops.multiply(forehead, edge)


def belt_waist_context(before: Image.Image, after: Image.Image, labels: dict[int, str],
                       belt: Image.Image, region: Image.Image) -> Image.Image:
    """Keep the generated strap and the fabric folds around it, including the sides of the waist."""
    x0, y0, x1, y1 = belt.getbbox()
    height = y1 - y0
    clothing = {"top", "dress", "belt", *_BOTTOM_LABELS}
    with (_mask(before, labels, clothing) as old_clothes, _mask(after, labels, clothing) as new_clothes,
          _mask(before, labels, {"arms", "hands"}) as old_skin,
          _mask(after, labels, {"arms", "hands"}) as new_skin, Image.new("L", before.size) as band):
        left, _, right, _ = region.getbbox()
        side = max(4, height // 2)
        ImageDraw.Draw(band).rectangle((max(left, x0 - side), y0 - max(4, height * 2),
                                        min(right, x1 + side) - 1, y1 + max(6, height * 3)), fill=255)
        with ImageChops.lighter(old_clothes, new_clothes) as clothes:
            with (clothes.filter(ImageFilter.MaxFilter(5)) as silhouette,
                  ImageChops.multiply(silhouette, band) as waist,
                  ImageChops.lighter(old_skin, new_skin) as skin):
                return ImageChops.subtract(waist, skin)


def neutralize_clothes(person: Image.Image, area: Image.Image, identity: Image.Image) -> Image.Image:
    with area.filter(ImageFilter.MaxFilter(13)) as expanded:
        with expanded.filter(ImageFilter.GaussianBlur(3)) as edge:
            with ImageChops.subtract(edge, identity) as mask, Image.new("RGB", person.size, (140, 140, 140)) as neutral:
                return Image.composite(neutral, person, mask)


def merge_clothing(current: Image.Image, result: Image.Image, source_area: Image.Image,
                   target_area: Image.Image, *, limit: Image.Image | None = None) -> Image.Image:
    # The union permits a different cut or sleeve length without regenerating
    # unselected regions or the original pose outside the replacement area.
    with ImageChops.lighter(source_area, target_area) as union:
        with union.filter(ImageFilter.MaxFilter(5)) as expanded:
            with expanded.filter(ImageFilter.GaussianBlur(2)) as mask:
                if limit is not None:
                    with limit.filter(ImageFilter.MinFilter(5)) as interior:
                        with interior.filter(ImageFilter.GaussianBlur(2)) as feather, ImageChops.multiply(mask, feather) as soft:
                            with ImageChops.multiply(soft, limit) as local:
                                return Image.composite(result, current, local)
                return Image.composite(result, current, mask)

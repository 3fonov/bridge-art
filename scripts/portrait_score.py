"""Fixed evaluation protocol for physical-width Bridge Art portraits."""
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageFilter, ImageOps

from bridge_art.portrait import prepare_target


@dataclass(frozen=True)
class Portrait:
    key: str
    title: str
    filename: str
    center_x: int
    forehead: int
    chin: int
    # Left eye, right eye, nose and mouth in the original, in image order.
    regions: tuple

    @property
    def crop(self):
        side = round((self.chin - self.forehead) / .9)
        x = self.center_x - side // 2
        y = (self.chin + self.forehead - side) // 2
        return x, y, x + side, y + side

    def prepare(self, folder):
        x, y, right, _ = self.crop
        with Image.open(folder / self.filename) as source:
            width, height = ImageOps.exif_transpose(source).size
        if x < 0 or y < 0 or right > width or self.crop[3] > height:
            raise ValueError(f'Check source dimensions for {self.key}')
        square, target, _ = prepare_target(folder / self.filename, self.crop)
        boxes = np.rint((np.asarray(self.regions) - [x, y, x, y]) * 192 / square.width)
        return square, target, boxes.astype(int).tolist()


PORTRAITS = (
    Portrait('buddha', 'Будда', 'budha.avif', 215, 115, 226,
             ((174, 133, 207, 161), (221, 133, 255, 161),
              (200, 150, 229, 179), (194, 177, 235, 199))),
    Portrait('retriever', 'Ретривер', 'Golden-Retriever.webp', 693, 424, 1170,
             ((464, 564, 614, 725), (753, 564, 912, 725),
              (566, 761, 817, 985), (536, 969, 850, 1128))),
    Portrait('mona', 'Мона Лиза', 'Mona_Lisa,_by_Leonardo_da_Vinci,_from_C2RMF_retouched.jpg.webp',
             235, 100, 269, ((180, 155, 217, 189), (228, 154, 275, 189),
                             (204, 179, 241, 225), (193, 221, 252, 248))),
    Portrait('me', 'Портрет', 'me.jpg', 367, 154, 518,
             ((255, 238, 346, 311), (383, 234, 475, 307),
              (316, 303, 420, 393), (295, 391, 443, 464))),
)

Y, X = np.ogrid[:192, :192]
INTERIOR = (X - 95.5)**2 + (Y - 95.5)**2 <= 89**2


def smooth(gray, radius):
    image = Image.fromarray(np.rint(gray * 255).astype(np.uint8))
    return np.asarray(image.filter(ImageFilter.GaussianBlur(radius)), dtype=float) / 255


def similarity(a, b):
    """Symmetric agreement in amplitude and direction. Inversion earns zero."""
    energy = np.sum(a*a + b*b)
    return float(np.clip(2 * np.sum(a*b) / energy, 0, 1)) if energy else 1.


def score(target, raster, boxes):
    """Compare two 192² grayscale images in [0,1]. No solver outputs as targets."""
    if target.shape != (192, 192) or raster.shape != target.shape or len(boxes) != 4:
        raise ValueError('Expected two 192x192 images and four regions')
    a, b = smooth(target, 2), smooth(raster, 2)
    parts = []
    for x, y, right, bottom in boxes:
        if not (0 <= x < right <= 192 and 0 <= y < bottom <= 192):
            raise ValueError('Invalid feature box')
        u, v = a[y:bottom, x:right], b[y:bottom, x:right]
        parts.append(similarity(u - u.mean(), v - v.mean()))
    features = float(np.mean(parts))
    gradients = similarity(*(np.stack(np.gradient(img))[:, INTERIOR] for img in (a, b)))
    difference = smooth(target, 4) - smooth(raster, 4)
    tone = 1 - float(np.sqrt(np.mean(difference[INTERIOR]**2)))
    return dict(score=45*features + 30*gradients + 25*tone,
                features=100*features, contours=100*gradients, tone=100*tone,
                regions=[100*n for n in parts])

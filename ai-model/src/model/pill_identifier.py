"""
MedBuddy Pill Identifier
ML-based system for identifying pills by their physical characteristics:
- Color (primary and secondary)
- Shape (round, oval, capsule, etc.)
- Size (diameter in mm)
- Imprint (numbers, letters, logos)

Uses computer vision and OCR to analyze pill images.
"""

import os
import json
import re
from dataclasses import dataclass, asdict
from typing import Dict, List, Optional, Tuple, Any
from pathlib import Path
from enum import Enum

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from torchvision import transforms, models


# MARK: - Enums for Pill Characteristics

class PillColor(Enum):
    """Standard pill colors from FDA/NIH classification."""
    WHITE = "white"
    OFF_WHITE = "off-white"
    BEIGE = "beige"
    YELLOW = "yellow"
    ORANGE = "orange"
    PINK = "pink"
    RED = "red"
    PURPLE = "purple"
    BLUE = "blue"
    GREEN = "green"
    BROWN = "brown"
    TAN = "tan"
    GRAY = "gray"
    BLACK = "black"
    TURQUOISE = "turquoise"
    MAROON = "maroon"
    GOLD = "gold"
    CLEAR = "clear"


class PillShape(Enum):
    """Standard pill shapes from FDA/NIH classification."""
    ROUND = "round"
    OVAL = "oval"
    CAPSULE = "capsule"
    OBLONG = "oblong"
    RECTANGLE = "rectangle"
    SQUARE = "square"
    TRIANGLE = "triangle"
    DIAMOND = "diamond"
    PENTAGON = "pentagon"
    HEXAGON = "hexagon"
    OCTAGON = "octagon"
    SEMI_CIRCLE = "semi-circle"
    DOUBLE_CIRCLE = "double-circle"
    TEAR = "tear"
    FREEFORM = "freeform"
    BULLET = "bullet"
    BARREL = "barrel"


class PillScoring(Enum):
    """Pill scoring (break lines) patterns."""
    NONE = "none"
    SINGLE = "single"  # One line
    DOUBLE = "double"  # Cross pattern
    TRIPLE = "triple"
    QUADRUPLE = "quadruple"


# MARK: - Data Classes

@dataclass
class PillCharacteristics:
    """Extracted physical characteristics of a pill."""
    primary_color: str
    secondary_color: Optional[str]
    shape: str
    size_mm: float  # Longest dimension in mm
    thickness_mm: Optional[float]
    imprint_front: Optional[str]
    imprint_back: Optional[str]
    scoring: str
    coating: bool  # Has coating/film
    specks: bool  # Has colored specks
    confidence_scores: Dict[str, float]


@dataclass
class PillIdentificationResult:
    """Result of pill identification."""
    identified: bool
    primary_match: Optional[Dict[str, Any]]
    alternative_matches: List[Dict[str, Any]]
    extracted_characteristics: PillCharacteristics
    warnings: List[str]
    confidence: float


@dataclass
class PillDatabaseEntry:
    """Entry in the pill database."""
    ndc_code: str  # National Drug Code
    rxcui: Optional[str]  # RxNorm ID
    drug_name: str
    generic_name: str
    manufacturer: str
    strength: str
    primary_color: str
    secondary_color: Optional[str]
    shape: str
    size_mm: float
    imprint: str
    image_url: Optional[str]
    dea_schedule: Optional[str]  # For controlled substances


# MARK: - Color Detection Model

class PillColorClassifier(nn.Module):
    """
    CNN-based classifier for pill colors.
    Handles multi-label classification for pills with multiple colors.
    """

    def __init__(self, num_colors: int = 18):
        super().__init__()

        # Use pretrained ResNet as backbone
        self.backbone = models.resnet18(weights=models.ResNet18_Weights.IMAGENET1K_V1)

        # Replace final layer for color classification
        num_features = self.backbone.fc.in_features
        self.backbone.fc = nn.Identity()

        # Multi-label color classification (can have primary + secondary)
        self.color_head = nn.Sequential(
            nn.Linear(num_features, 256),
            nn.ReLU(),
            nn.Dropout(0.3),
            nn.Linear(256, num_colors),
            nn.Sigmoid()  # Multi-label
        )

        # Color names for output
        self.color_names = [c.value for c in PillColor]

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        features = self.backbone(x)
        return self.color_head(features)

    def predict_colors(self, x: torch.Tensor, threshold: float = 0.5) -> List[Tuple[str, float]]:
        """Predict colors with confidence scores."""
        with torch.no_grad():
            probs = self.forward(x)

        results = []
        for i, (name, prob) in enumerate(zip(self.color_names, probs[0])):
            if prob > threshold:
                results.append((name, prob.item()))

        # Sort by confidence
        results.sort(key=lambda x: x[1], reverse=True)
        return results


# MARK: - Shape Detection Model

class PillShapeClassifier(nn.Module):
    """
    CNN-based classifier for pill shapes.
    Uses contour analysis combined with learned features.
    """

    def __init__(self, num_shapes: int = 17):
        super().__init__()

        # Use pretrained EfficientNet for better accuracy
        self.backbone = models.efficientnet_b0(weights=models.EfficientNet_B0_Weights.IMAGENET1K_V1)

        # Replace classifier
        num_features = self.backbone.classifier[1].in_features
        self.backbone.classifier = nn.Identity()

        self.shape_head = nn.Sequential(
            nn.Linear(num_features, 256),
            nn.ReLU(),
            nn.Dropout(0.3),
            nn.Linear(256, num_shapes)
        )

        self.shape_names = [s.value for s in PillShape]

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        features = self.backbone(x)
        return self.shape_head(features)

    def predict_shape(self, x: torch.Tensor) -> Tuple[str, float]:
        """Predict shape with confidence."""
        with torch.no_grad():
            logits = self.forward(x)
            probs = F.softmax(logits, dim=1)
            conf, idx = probs.max(dim=1)

        return self.shape_names[idx.item()], conf.item()


# MARK: - Imprint OCR Model

class PillImprintOCR(nn.Module):
    """
    OCR model specialized for reading pill imprints.
    Handles rotated, embossed, and debossed text.
    """

    def __init__(self, vocab_size: int = 128, max_length: int = 20):
        super().__init__()
        self.max_length = max_length

        # CNN encoder for image features
        self.encoder = nn.Sequential(
            nn.Conv2d(1, 64, 3, padding=1),
            nn.ReLU(),
            nn.MaxPool2d(2),
            nn.Conv2d(64, 128, 3, padding=1),
            nn.ReLU(),
            nn.MaxPool2d(2),
            nn.Conv2d(128, 256, 3, padding=1),
            nn.ReLU(),
            nn.MaxPool2d(2),
            nn.Conv2d(256, 512, 3, padding=1),
            nn.ReLU(),
            nn.AdaptiveAvgPool2d((1, None))  # Keep width for sequence
        )

        # LSTM decoder for character sequence
        self.decoder = nn.LSTM(
            input_size=512,
            hidden_size=256,
            num_layers=2,
            bidirectional=True,
            batch_first=True
        )

        # Character classifier
        self.classifier = nn.Linear(512, vocab_size)

        # Vocabulary (ASCII printable + special tokens)
        self.vocab = {i: chr(i) for i in range(32, 127)}
        self.vocab[0] = '<blank>'
        self.vocab[1] = '<unk>'

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        # x: [batch, 1, H, W] - grayscale image
        features = self.encoder(x)  # [batch, 512, 1, W']
        features = features.squeeze(2).permute(0, 2, 1)  # [batch, W', 512]

        decoded, _ = self.decoder(features)  # [batch, W', 512]
        logits = self.classifier(decoded)  # [batch, W', vocab_size]

        return logits

    def decode_ctc(self, logits: torch.Tensor) -> str:
        """Decode CTC output to text."""
        # Greedy decoding
        predictions = logits.argmax(dim=-1)

        # Remove duplicates and blanks
        decoded = []
        prev = None
        for idx in predictions[0]:
            idx = idx.item()
            if idx != 0 and idx != prev:  # Not blank and not duplicate
                if idx in self.vocab:
                    decoded.append(self.vocab[idx])
            prev = idx

        return ''.join(decoded).strip()


# MARK: - Size Estimation

class PillSizeEstimator:
    """
    Estimates pill size in millimeters from image.
    Uses reference object or known camera parameters.
    """

    def __init__(self, reference_size_mm: float = None):
        self.reference_size_mm = reference_size_mm  # If using reference object

        # Default calibration (adjust based on camera)
        self.pixels_per_mm = 10.0  # Approximate

    def estimate_size(
        self,
        image: np.ndarray,
        pill_mask: np.ndarray,
        reference_mask: Optional[np.ndarray] = None
    ) -> Tuple[float, float]:
        """
        Estimate pill dimensions in mm.

        Returns:
            Tuple of (length_mm, width_mm)
        """
        # Find pill contour
        import cv2
        contours, _ = cv2.findContours(
            pill_mask.astype(np.uint8),
            cv2.RETR_EXTERNAL,
            cv2.CHAIN_APPROX_SIMPLE
        )

        if not contours:
            return 0.0, 0.0

        # Get largest contour (the pill)
        pill_contour = max(contours, key=cv2.contourArea)

        # Fit minimum bounding rectangle
        rect = cv2.minAreaRect(pill_contour)
        width_px, height_px = rect[1]

        # Ensure length > width
        length_px = max(width_px, height_px)
        width_px = min(width_px, height_px)

        # Calibrate using reference if available
        if reference_mask is not None and self.reference_size_mm is not None:
            ref_contours, _ = cv2.findContours(
                reference_mask.astype(np.uint8),
                cv2.RETR_EXTERNAL,
                cv2.CHAIN_APPROX_SIMPLE
            )
            if ref_contours:
                ref_contour = max(ref_contours, key=cv2.contourArea)
                ref_rect = cv2.minAreaRect(ref_contour)
                ref_size_px = max(ref_rect[1])
                self.pixels_per_mm = ref_size_px / self.reference_size_mm

        # Convert to mm
        length_mm = length_px / self.pixels_per_mm
        width_mm = width_px / self.pixels_per_mm

        return round(length_mm, 1), round(width_mm, 1)


# MARK: - Main Pill Identifier

class PillIdentifier:
    """
    Main pill identification system.
    Combines all sub-models to identify pills from images.
    """

    def __init__(
        self,
        database_path: Optional[str] = None,
        model_dir: Optional[str] = None,
        device: str = "cpu"
    ):
        self.device = device

        # Initialize sub-models
        self.color_classifier = PillColorClassifier().to(device)
        self.shape_classifier = PillShapeClassifier().to(device)
        self.imprint_ocr = PillImprintOCR().to(device)
        self.size_estimator = PillSizeEstimator()

        # Load model weights if available
        if model_dir:
            self._load_models(model_dir)

        # Load pill database
        self.database: List[PillDatabaseEntry] = []
        if database_path:
            self._load_database(database_path)

        # Image preprocessing
        self.transform = transforms.Compose([
            transforms.ToPILImage(),
            transforms.Resize((224, 224)),
            transforms.ToTensor(),
            transforms.Normalize(
                mean=[0.485, 0.456, 0.406],
                std=[0.229, 0.224, 0.225]
            )
        ])

        self.gray_transform = transforms.Compose([
            transforms.ToPILImage(),
            transforms.Grayscale(),
            transforms.Resize((64, 256)),
            transforms.ToTensor()
        ])

    def _load_models(self, model_dir: str):
        """Load pretrained model weights."""
        model_dir = Path(model_dir)

        if (model_dir / "color_classifier.pt").exists():
            self.color_classifier.load_state_dict(
                torch.load(model_dir / "color_classifier.pt", map_location=self.device)
            )

        if (model_dir / "shape_classifier.pt").exists():
            self.shape_classifier.load_state_dict(
                torch.load(model_dir / "shape_classifier.pt", map_location=self.device)
            )

        if (model_dir / "imprint_ocr.pt").exists():
            self.imprint_ocr.load_state_dict(
                torch.load(model_dir / "imprint_ocr.pt", map_location=self.device)
            )

    def _load_database(self, database_path: str):
        """Load pill database from JSON."""
        with open(database_path) as f:
            data = json.load(f)

        self.database = [
            PillDatabaseEntry(**entry) for entry in data.get("pills", [])
        ]

        print(f"Loaded {len(self.database)} pills into database")

    def preprocess_image(self, image: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        """
        Preprocess image: segment pill from background.

        Returns:
            Tuple of (cropped_pill_image, pill_mask)
        """
        import cv2

        # Convert to HSV for better segmentation
        if len(image.shape) == 2:
            image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)

        hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)

        # Threshold to find pill (assuming light background)
        # Adjust these thresholds based on your setup
        lower = np.array([0, 0, 50])
        upper = np.array([180, 255, 255])
        mask = cv2.inRange(hsv, lower, upper)

        # Clean up mask
        kernel = np.ones((5, 5), np.uint8)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)

        # Find largest contour (the pill)
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        if not contours:
            return image, mask

        pill_contour = max(contours, key=cv2.contourArea)

        # Create clean mask from contour
        clean_mask = np.zeros_like(mask)
        cv2.drawContours(clean_mask, [pill_contour], -1, 255, -1)

        # Get bounding box and crop
        x, y, w, h = cv2.boundingRect(pill_contour)
        padding = 10
        x = max(0, x - padding)
        y = max(0, y - padding)
        w = min(image.shape[1] - x, w + 2 * padding)
        h = min(image.shape[0] - y, h + 2 * padding)

        cropped = image[y:y+h, x:x+w]
        cropped_mask = clean_mask[y:y+h, x:x+w]

        return cropped, cropped_mask

    def extract_characteristics(self, image: np.ndarray) -> PillCharacteristics:
        """
        Extract all physical characteristics from a pill image.
        """
        # Preprocess
        cropped, mask = self.preprocess_image(image)

        # Prepare tensor for CNN models
        img_tensor = self.transform(cropped).unsqueeze(0).to(self.device)

        # Predict colors
        self.color_classifier.eval()
        colors = self.color_classifier.predict_colors(img_tensor, threshold=0.3)
        primary_color = colors[0][0] if colors else "unknown"
        secondary_color = colors[1][0] if len(colors) > 1 else None

        # Predict shape
        self.shape_classifier.eval()
        shape, shape_conf = self.shape_classifier.predict_shape(img_tensor)

        # Read imprint
        self.imprint_ocr.eval()
        gray_tensor = self.gray_transform(cropped).unsqueeze(0).to(self.device)
        with torch.no_grad():
            ocr_logits = self.imprint_ocr(gray_tensor)
        imprint = self.imprint_ocr.decode_ctc(ocr_logits)

        # Clean imprint (remove noise, normalize)
        imprint = self._clean_imprint(imprint)

        # Estimate size
        length_mm, width_mm = self.size_estimator.estimate_size(image, mask)

        # Detect scoring (break lines)
        scoring = self._detect_scoring(cropped, mask)

        # Detect coating
        coating = self._detect_coating(cropped)

        # Detect specks
        specks = self._detect_specks(cropped, primary_color)

        return PillCharacteristics(
            primary_color=primary_color,
            secondary_color=secondary_color,
            shape=shape,
            size_mm=length_mm,
            thickness_mm=None,  # Would need side view
            imprint_front=imprint if imprint else None,
            imprint_back=None,  # Would need flip
            scoring=scoring,
            coating=coating,
            specks=specks,
            confidence_scores={
                "color": colors[0][1] if colors else 0.0,
                "shape": shape_conf,
                "imprint": 0.8 if imprint else 0.0,  # Placeholder
            }
        )

    def _clean_imprint(self, imprint: str) -> str:
        """Clean and normalize imprint text."""
        if not imprint:
            return ""

        # Remove non-alphanumeric except common separators
        cleaned = re.sub(r'[^A-Za-z0-9\-/]', '', imprint)

        # Uppercase for consistency
        return cleaned.upper()

    def _detect_scoring(self, image: np.ndarray, mask: np.ndarray) -> str:
        """Detect scoring (break lines) on pill."""
        import cv2

        # Convert to grayscale
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if len(image.shape) == 3 else image

        # Edge detection
        edges = cv2.Canny(gray, 50, 150)

        # Apply mask
        edges = cv2.bitwise_and(edges, edges, mask=mask)

        # Detect lines using Hough transform
        lines = cv2.HoughLinesP(edges, 1, np.pi/180, threshold=30, minLineLength=20, maxLineGap=10)

        if lines is None:
            return PillScoring.NONE.value

        # Count significant lines (likely scoring)
        significant_lines = len([l for l in lines if l[0][2] - l[0][0] > 15 or l[0][3] - l[0][1] > 15])

        if significant_lines >= 4:
            return PillScoring.DOUBLE.value
        elif significant_lines >= 2:
            return PillScoring.SINGLE.value

        return PillScoring.NONE.value

    def _detect_coating(self, image: np.ndarray) -> bool:
        """Detect if pill has a glossy coating."""
        import cv2

        # Check for specular highlights (indicates coating)
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if len(image.shape) == 3 else image

        # Count very bright pixels
        bright_pixels = np.sum(gray > 240)
        total_pixels = gray.size

        # If more than 5% is very bright, likely has coating
        return (bright_pixels / total_pixels) > 0.05

    def _detect_specks(self, image: np.ndarray, primary_color: str) -> bool:
        """Detect if pill has colored specks."""
        import cv2

        # Convert to HSV
        hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV) if len(image.shape) == 3 else image

        # Calculate color variance
        saturation = hsv[:, :, 1] if len(hsv.shape) == 3 else hsv

        # High variance in saturation indicates specks
        variance = np.var(saturation)

        return variance > 500  # Threshold based on typical pills

    def identify(self, image: np.ndarray) -> PillIdentificationResult:
        """
        Identify a pill from an image.

        Args:
            image: BGR image of the pill

        Returns:
            PillIdentificationResult with matches and characteristics
        """
        # Extract characteristics
        characteristics = self.extract_characteristics(image)

        # Search database for matches
        matches = self._search_database(characteristics)

        # Generate warnings
        warnings = []

        if not matches:
            warnings.append("No exact match found in database. Please verify with a pharmacist.")

        if characteristics.confidence_scores.get("shape", 0) < 0.7:
            warnings.append("Shape detection confidence is low. Try taking a clearer photo.")

        if not characteristics.imprint_front:
            warnings.append("No imprint detected. Many pills have imprints that help with identification.")

        # Check for controlled substances
        if matches and matches[0].get("dea_schedule"):
            warnings.append(f"⚠️ This may be a controlled substance (Schedule {matches[0]['dea_schedule']})")

        return PillIdentificationResult(
            identified=len(matches) > 0,
            primary_match=matches[0] if matches else None,
            alternative_matches=matches[1:5] if len(matches) > 1 else [],
            extracted_characteristics=characteristics,
            warnings=warnings,
            confidence=matches[0].get("match_score", 0.0) if matches else 0.0
        )

    def _search_database(self, characteristics: PillCharacteristics) -> List[Dict[str, Any]]:
        """
        Search pill database for matches based on characteristics.
        """
        matches = []

        for pill in self.database:
            score = self._calculate_match_score(characteristics, pill)

            if score > 0.3:  # Minimum match threshold
                matches.append({
                    "ndc_code": pill.ndc_code,
                    "drug_name": pill.drug_name,
                    "generic_name": pill.generic_name,
                    "manufacturer": pill.manufacturer,
                    "strength": pill.strength,
                    "imprint": pill.imprint,
                    "color": pill.primary_color,
                    "shape": pill.shape,
                    "size_mm": pill.size_mm,
                    "image_url": pill.image_url,
                    "dea_schedule": pill.dea_schedule,
                    "match_score": score
                })

        # Sort by match score
        matches.sort(key=lambda x: x["match_score"], reverse=True)

        return matches

    def _calculate_match_score(self, characteristics: PillCharacteristics, pill: PillDatabaseEntry) -> float:
        """Calculate match score between extracted characteristics and database entry."""
        score = 0.0
        weights = {
            "imprint": 0.4,  # Most important
            "color": 0.2,
            "shape": 0.2,
            "size": 0.2,
        }

        # Imprint match (most important)
        if characteristics.imprint_front and pill.imprint:
            char_imprint = characteristics.imprint_front.upper()
            pill_imprint = pill.imprint.upper()

            if char_imprint == pill_imprint:
                score += weights["imprint"]
            elif char_imprint in pill_imprint or pill_imprint in char_imprint:
                score += weights["imprint"] * 0.5

        # Color match
        if characteristics.primary_color.lower() == pill.primary_color.lower():
            score += weights["color"]
        elif characteristics.secondary_color and \
             characteristics.secondary_color.lower() == pill.primary_color.lower():
            score += weights["color"] * 0.5

        # Shape match
        if characteristics.shape.lower() == pill.shape.lower():
            score += weights["shape"]

        # Size match (within 2mm tolerance)
        if pill.size_mm and characteristics.size_mm:
            size_diff = abs(characteristics.size_mm - pill.size_mm)
            if size_diff <= 2:
                score += weights["size"] * (1 - size_diff / 2)

        return score


# MARK: - API Interface

def create_pill_identifier(
    database_path: Optional[str] = None,
    model_dir: Optional[str] = None,
    device: str = "cuda" if torch.cuda.is_available() else "cpu"
) -> PillIdentifier:
    """
    Factory function to create a PillIdentifier instance.

    Args:
        database_path: Path to pill database JSON
        model_dir: Directory containing model weights
        device: Device to run inference on

    Returns:
        Configured PillIdentifier instance
    """
    return PillIdentifier(
        database_path=database_path,
        model_dir=model_dir,
        device=device
    )


# MARK: - Training Data Generator

class PillDatasetGenerator:
    """
    Generates training data from NIH Pillbox and FDA databases.
    """

    def __init__(self, output_dir: str):
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def download_nih_pillbox(self):
        """
        Download pill data from NIH Pillbox (archived) or similar sources.
        Note: NIH Pillbox was discontinued, use alternative sources.
        """
        # FDA NDC Directory
        fda_url = "https://download.open.fda.gov/drug/ndc/drug-ndc-0001-of-0001.json.zip"

        # This would download and process FDA data
        print("Download pill data from FDA NDC Directory")
        print(f"URL: {fda_url}")
        print("Process and save to:", self.output_dir / "pills.json")

    def create_sample_database(self) -> str:
        """Create a sample pill database for testing."""
        sample_pills = [
            {
                "ndc_code": "00071-0155-23",
                "rxcui": "197381",
                "drug_name": "Lisinopril",
                "generic_name": "lisinopril",
                "manufacturer": "Pfizer",
                "strength": "10 mg",
                "primary_color": "pink",
                "secondary_color": None,
                "shape": "round",
                "size_mm": 8.0,
                "imprint": "PD 155",
                "image_url": None,
                "dea_schedule": None
            },
            {
                "ndc_code": "00093-7180-01",
                "rxcui": "197319",
                "drug_name": "Metformin HCl",
                "generic_name": "metformin hydrochloride",
                "manufacturer": "Teva",
                "strength": "500 mg",
                "primary_color": "white",
                "secondary_color": None,
                "shape": "round",
                "size_mm": 11.0,
                "imprint": "93 7180",
                "image_url": None,
                "dea_schedule": None
            },
            {
                "ndc_code": "00591-5660-01",
                "rxcui": "197591",
                "drug_name": "Atorvastatin Calcium",
                "generic_name": "atorvastatin",
                "manufacturer": "Watson",
                "strength": "20 mg",
                "primary_color": "white",
                "secondary_color": None,
                "shape": "oval",
                "size_mm": 12.0,
                "imprint": "PD 156 20",
                "image_url": None,
                "dea_schedule": None
            },
            {
                "ndc_code": "00074-3799-13",
                "rxcui": "197380",
                "drug_name": "Hydrocodone/Acetaminophen",
                "generic_name": "hydrocodone bitartrate and acetaminophen",
                "manufacturer": "AbbVie",
                "strength": "5-325 mg",
                "primary_color": "white",
                "secondary_color": None,
                "shape": "oblong",
                "size_mm": 14.0,
                "imprint": "M365",
                "image_url": None,
                "dea_schedule": "II"
            },
            {
                "ndc_code": "00378-1800-01",
                "rxcui": "314076",
                "drug_name": "Alprazolam",
                "generic_name": "alprazolam",
                "manufacturer": "Mylan",
                "strength": "0.5 mg",
                "primary_color": "orange",
                "secondary_color": None,
                "shape": "oval",
                "size_mm": 9.0,
                "imprint": "MYLAN A3",
                "image_url": None,
                "dea_schedule": "IV"
            },
        ]

        output_file = self.output_dir / "pills.json"
        with open(output_file, "w") as f:
            json.dump({"pills": sample_pills}, f, indent=2)

        return str(output_file)

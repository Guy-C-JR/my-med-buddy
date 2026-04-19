"""
Pill Identification Service
Handles pill image processing and database lookups.
"""

import base64
import io
import json
import logging
import os
from dataclasses import dataclass, asdict
from typing import Dict, List, Optional, Any
from pathlib import Path

# Optional numeric dependency
try:
    import numpy as np
    HAS_NUMPY = True
except ImportError:
    np = None  # type: ignore[assignment]
    HAS_NUMPY = False

# Conditional imports for image processing
try:
    from PIL import Image
    HAS_PIL = HAS_NUMPY
except ImportError:
    HAS_PIL = False

try:
    import cv2
    HAS_CV2 = HAS_NUMPY
except ImportError:
    HAS_CV2 = False

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@dataclass
class PillCharacteristics:
    """Extracted characteristics from pill image."""
    primary_color: str
    secondary_color: Optional[str]
    shape: str
    size_mm: float
    imprint_front: Optional[str]
    imprint_back: Optional[str]
    scoring: str
    coating: bool
    specks: bool
    confidence_scores: Dict[str, float]


@dataclass
class PillMatch:
    """A matched pill from the database."""
    ndc_code: str
    drug_name: str
    generic_name: str
    manufacturer: str
    strength: str
    imprint: str
    color: str
    shape: str
    size_mm: float
    image_url: Optional[str]
    dea_schedule: Optional[str]
    match_score: float


@dataclass
class PillIdentificationResult:
    """Complete identification result."""
    identified: bool
    primary_match: Optional[PillMatch]
    alternative_matches: List[PillMatch]
    extracted_characteristics: PillCharacteristics
    warnings: List[str]
    confidence: float


class PillDatabase:
    """
    In-memory pill database for quick lookups.
    In production, this would be backed by a proper database.
    """

    def __init__(self, database_path: Optional[str] = None):
        self.pills: List[Dict[str, Any]] = []
        self.imprint_index: Dict[str, List[int]] = {}
        self.color_index: Dict[str, List[int]] = {}
        self.shape_index: Dict[str, List[int]] = {}
        self.source_path: str = "embedded_sample"

        if database_path and Path(database_path).exists():
            self.load(database_path)
        else:
            self._load_sample_data()

    def load(self, path: str):
        """Load pill database from JSON file."""
        with open(path) as f:
            data = json.load(f)
        self.pills = data.get("pills", [])
        self.source_path = str(Path(path).resolve())
        self._build_indexes()

    def _load_sample_data(self):
        """Load sample pill data for development."""
        self.pills = [
            {
                "ndc_code": "00071-0155-23",
                "drug_name": "Lisinopril",
                "generic_name": "lisinopril",
                "manufacturer": "Pfizer",
                "strength": "10 mg",
                "primary_color": "pink",
                "shape": "round",
                "size_mm": 8.0,
                "imprint": "PD 155",
                "dea_schedule": None
            },
            {
                "ndc_code": "00093-7180-01",
                "drug_name": "Metformin HCl",
                "generic_name": "metformin hydrochloride",
                "manufacturer": "Teva",
                "strength": "500 mg",
                "primary_color": "white",
                "shape": "round",
                "size_mm": 11.0,
                "imprint": "93 7180",
                "dea_schedule": None
            },
            {
                "ndc_code": "00591-5660-01",
                "drug_name": "Atorvastatin Calcium",
                "generic_name": "atorvastatin",
                "manufacturer": "Watson",
                "strength": "20 mg",
                "primary_color": "white",
                "shape": "oval",
                "size_mm": 12.0,
                "imprint": "PD 156 20",
                "dea_schedule": None
            },
            {
                "ndc_code": "00074-3799-13",
                "drug_name": "Norco",
                "generic_name": "hydrocodone bitartrate and acetaminophen",
                "manufacturer": "AbbVie",
                "strength": "5-325 mg",
                "primary_color": "white",
                "shape": "oblong",
                "size_mm": 14.0,
                "imprint": "M365",
                "dea_schedule": "II"
            },
            {
                "ndc_code": "00378-1800-01",
                "drug_name": "Alprazolam",
                "generic_name": "alprazolam",
                "manufacturer": "Mylan",
                "strength": "0.5 mg",
                "primary_color": "orange",
                "shape": "oval",
                "size_mm": 9.0,
                "imprint": "MYLAN A3",
                "dea_schedule": "IV"
            },
            {
                "ndc_code": "68180-0757-01",
                "drug_name": "Amlodipine Besylate",
                "generic_name": "amlodipine",
                "manufacturer": "Lupin",
                "strength": "5 mg",
                "primary_color": "white",
                "shape": "round",
                "size_mm": 7.0,
                "imprint": "LU E12",
                "dea_schedule": None
            },
            {
                "ndc_code": "00093-5057-01",
                "drug_name": "Omeprazole",
                "generic_name": "omeprazole",
                "manufacturer": "Teva",
                "strength": "20 mg",
                "primary_color": "purple",
                "shape": "capsule",
                "size_mm": 19.0,
                "imprint": "TEVA 5057",
                "dea_schedule": None
            },
            {
                "ndc_code": "00179-1123-20",
                "drug_name": "Levothyroxine Sodium",
                "generic_name": "levothyroxine",
                "manufacturer": "Kaiser",
                "strength": "50 mcg",
                "primary_color": "white",
                "shape": "round",
                "size_mm": 6.0,
                "imprint": "M L 5",
                "dea_schedule": None
            },
            {
                "ndc_code": "68462-0254-29",
                "drug_name": "Gabapentin",
                "generic_name": "gabapentin",
                "manufacturer": "Glenmark",
                "strength": "300 mg",
                "primary_color": "yellow",
                "shape": "capsule",
                "size_mm": 21.0,
                "imprint": "IG321",
                "dea_schedule": None
            },
            {
                "ndc_code": "31722-0210-10",
                "drug_name": "Clopidogrel",
                "generic_name": "clopidogrel",
                "manufacturer": "Camber",
                "strength": "75 mg",
                "primary_color": "pink",
                "shape": "round",
                "size_mm": 9.0,
                "imprint": "C 75",
                "dea_schedule": None
            },
        ]
        self._build_indexes()

    def _build_indexes(self):
        """Build lookup indexes for fast searching."""
        self.imprint_index.clear()
        self.color_index.clear()
        self.shape_index.clear()

        for idx, pill in enumerate(self.pills):
            # Imprint index
            imprint = pill.get("imprint", "").upper().replace(" ", "")
            if imprint:
                if imprint not in self.imprint_index:
                    self.imprint_index[imprint] = []
                self.imprint_index[imprint].append(idx)

            # Color index
            color = pill.get("primary_color", "").lower()
            if color:
                if color not in self.color_index:
                    self.color_index[color] = []
                self.color_index[color].append(idx)

            # Shape index
            shape = pill.get("shape", "").lower()
            if shape:
                if shape not in self.shape_index:
                    self.shape_index[shape] = []
                self.shape_index[shape].append(idx)

    def stats(self) -> Dict[str, Any]:
        """Return dataset stats for monitoring and QA."""
        with_imprint = sum(1 for pill in self.pills if (pill.get("imprint") or "").strip())
        with_image = sum(1 for pill in self.pills if (pill.get("image_url") or "").strip())
        return {
            "source_path": self.source_path,
            "pill_count": len(self.pills),
            "with_imprint_count": with_imprint,
            "with_image_count": with_image,
            "distinct_colors": sorted(self.color_index.keys()),
            "distinct_shapes": sorted(self.shape_index.keys()),
        }

    def search(
        self,
        characteristics: PillCharacteristics,
        limit: int = 10
    ) -> List[PillMatch]:
        """
        Search for matching pills based on characteristics.
        """
        candidates = set(range(len(self.pills)))

        # Filter by imprint first (most specific)
        if characteristics.imprint_front:
            imprint = characteristics.imprint_front.upper().replace(" ", "")
            imprint_matches = set()
            for key, indices in self.imprint_index.items():
                if imprint in key or key in imprint:
                    imprint_matches.update(indices)
            if imprint_matches:
                candidates = candidates.intersection(imprint_matches)

        # Calculate match scores for candidates
        matches = []
        for idx in candidates:
            pill = self.pills[idx]
            score = self._calculate_match_score(characteristics, pill)
            if score > 0.2:  # Minimum threshold
                matches.append(PillMatch(
                    ndc_code=pill.get("ndc_code", ""),
                    drug_name=pill.get("drug_name", ""),
                    generic_name=pill.get("generic_name", ""),
                    manufacturer=pill.get("manufacturer", ""),
                    strength=pill.get("strength", ""),
                    imprint=pill.get("imprint", ""),
                    color=pill.get("primary_color", ""),
                    shape=pill.get("shape", ""),
                    size_mm=pill.get("size_mm", 0.0),
                    image_url=pill.get("image_url"),
                    dea_schedule=pill.get("dea_schedule"),
                    match_score=score
                ))

        # Sort by match score
        matches.sort(key=lambda x: x.match_score, reverse=True)
        return matches[:limit]

    def _calculate_match_score(
        self,
        characteristics: PillCharacteristics,
        pill: Dict[str, Any]
    ) -> float:
        """Calculate how well characteristics match a pill entry."""
        score = 0.0

        # Imprint match (40% weight)
        if characteristics.imprint_front and pill.get("imprint"):
            char_imprint = characteristics.imprint_front.upper().replace(" ", "")
            pill_imprint = pill["imprint"].upper().replace(" ", "")
            if char_imprint == pill_imprint:
                score += 0.4
            elif char_imprint in pill_imprint or pill_imprint in char_imprint:
                score += 0.2

        # Color match (20% weight)
        if characteristics.primary_color.lower() == pill.get("primary_color", "").lower():
            score += 0.2

        # Shape match (20% weight)
        if characteristics.shape.lower() == pill.get("shape", "").lower():
            score += 0.2

        # Size match (20% weight, within 3mm tolerance)
        if pill.get("size_mm"):
            size_diff = abs(characteristics.size_mm - pill["size_mm"])
            if size_diff <= 3:
                score += 0.2 * (1 - size_diff / 3)

        return score


class PillIdentificationService:
    """
    Main service for pill identification.
    Coordinates image processing and database lookup.
    """

    def __init__(self, database: Optional[PillDatabase] = None):
        self.database = database or PillDatabase()

        # Color detection parameters
        self.color_ranges = {
            "white": ([0, 0, 180], [180, 30, 255]),
            "off-white": ([0, 0, 150], [180, 50, 200]),
            "yellow": ([20, 100, 100], [40, 255, 255]),
            "orange": ([10, 100, 100], [25, 255, 255]),
            "pink": ([150, 30, 150], [180, 150, 255]),
            "red": ([0, 100, 100], [10, 255, 255]),
            "purple": ([130, 50, 50], [160, 255, 255]),
            "blue": ([100, 50, 50], [130, 255, 255]),
            "green": ([40, 50, 50], [80, 255, 255]),
            "brown": ([10, 50, 50], [30, 200, 150]),
            "tan": ([15, 30, 100], [35, 100, 200]),
            "gray": ([0, 0, 80], [180, 30, 160]),
        }

    def identify_from_base64(self, image_base64: str) -> PillIdentificationResult:
        """
        Identify a pill from a base64-encoded image.
        """
        # Decode image
        try:
            image_data = base64.b64decode(image_base64)
            if HAS_PIL and HAS_NUMPY:
                image = Image.open(io.BytesIO(image_data))
                image_array = np.array(image)
            else:
                # Fallback when numeric/image stack is unavailable in local dev.
                logger.warning("Pill vision deps unavailable, using placeholder image processing")
                image_array = [[0, 0, 0] for _ in range(224 * 224)]
        except Exception as e:
            logger.error(f"Failed to decode image: {e}")
            return self._create_error_result("Failed to decode image")

        return self.identify(image_array)

    def identify(self, image: Any) -> PillIdentificationResult:
        """
        Identify a pill from an image array.
        """
        # Extract characteristics
        characteristics = self._extract_characteristics(image)

        # Search database
        matches = self.database.search(characteristics)

        # Generate warnings
        warnings = []
        if not matches:
            warnings.append("No matching pills found in database. Consult a pharmacist.")
        elif matches[0].match_score < 0.5:
            warnings.append("Low confidence match. Verification recommended.")

        if matches and matches[0].dea_schedule:
            warnings.append(f"⚠️ Potential controlled substance (Schedule {matches[0].dea_schedule})")

        if not characteristics.imprint_front:
            warnings.append("No imprint detected. Try taking a clearer photo.")

        return PillIdentificationResult(
            identified=len(matches) > 0 and matches[0].match_score > 0.3,
            primary_match=matches[0] if matches else None,
            alternative_matches=matches[1:5] if len(matches) > 1 else [],
            extracted_characteristics=characteristics,
            warnings=warnings,
            confidence=matches[0].match_score if matches else 0.0
        )

    def _extract_characteristics(self, image: Any) -> PillCharacteristics:
        """
        Extract physical characteristics from pill image.
        """
        # Detect color
        primary_color, secondary_color = self._detect_color(image)

        # Detect shape
        shape = self._detect_shape(image)

        # Estimate size (assuming standard camera setup)
        size_mm = self._estimate_size(image)

        # Detect imprint (simplified - would use OCR model in production)
        imprint = self._detect_imprint(image)

        # Detect scoring lines
        scoring = self._detect_scoring(image)

        # Detect coating
        coating = self._detect_coating(image)

        # Detect specks
        specks = self._detect_specks(image)

        return PillCharacteristics(
            primary_color=primary_color,
            secondary_color=secondary_color,
            shape=shape,
            size_mm=size_mm,
            imprint_front=imprint,
            imprint_back=None,
            scoring=scoring,
            coating=coating,
            specks=specks,
            confidence_scores={
                "color": 0.8,
                "shape": 0.7,
                "imprint": 0.6 if imprint else 0.0,
            }
        )

    def _detect_color(self, image: Any) -> tuple:
        """Detect primary and secondary colors."""
        if not HAS_CV2:
            return "white", None

        try:
            # Convert to HSV
            hsv = cv2.cvtColor(image, cv2.COLOR_RGB2HSV)

            # Calculate average hue, saturation, value
            avg_h = np.mean(hsv[:, :, 0])
            avg_s = np.mean(hsv[:, :, 1])
            avg_v = np.mean(hsv[:, :, 2])

            # Simple color classification
            if avg_s < 30:  # Low saturation = grayscale
                if avg_v > 200:
                    return "white", None
                elif avg_v > 100:
                    return "gray", None
                else:
                    return "black", None

            # Classify by hue
            if avg_h < 15 or avg_h > 165:
                return "red", None
            elif avg_h < 25:
                return "orange", None
            elif avg_h < 40:
                return "yellow", None
            elif avg_h < 80:
                return "green", None
            elif avg_h < 130:
                return "blue", None
            else:
                return "purple", None
        except Exception:
            return "white", None

    def _detect_shape(self, image: Any) -> str:
        """Detect pill shape using contour analysis."""
        if not HAS_CV2:
            return "round"

        try:
            # Convert to grayscale and threshold
            gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
            _, thresh = cv2.threshold(gray, 127, 255, cv2.THRESH_BINARY)

            # Find contours
            contours, _ = cv2.findContours(thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

            if not contours:
                return "round"

            # Get largest contour
            contour = max(contours, key=cv2.contourArea)

            # Approximate contour
            epsilon = 0.02 * cv2.arcLength(contour, True)
            approx = cv2.approxPolyDP(contour, epsilon, True)

            # Classify by number of vertices and aspect ratio
            vertices = len(approx)
            rect = cv2.minAreaRect(contour)
            width, height = rect[1]
            aspect_ratio = max(width, height) / (min(width, height) + 0.001)

            if vertices <= 6:
                return "round"
            elif aspect_ratio > 2.5:
                return "capsule"
            elif aspect_ratio > 1.5:
                return "oval"
            elif vertices == 4:
                return "rectangle"
            else:
                return "round"
        except Exception:
            return "round"

    def _estimate_size(self, image: Any) -> float:
        """Estimate pill size in mm."""
        if not HAS_CV2:
            return 10.0

        try:
            # Convert to grayscale
            gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
            _, thresh = cv2.threshold(gray, 127, 255, cv2.THRESH_BINARY)

            # Find contours
            contours, _ = cv2.findContours(thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

            if not contours:
                return 10.0

            contour = max(contours, key=cv2.contourArea)
            rect = cv2.minAreaRect(contour)
            width, height = rect[1]

            # Estimate pixels per mm (assuming typical phone camera setup)
            # This would need calibration in production
            pixels_per_mm = image.shape[0] / 30.0  # Assume ~30mm visible area

            size_mm = max(width, height) / pixels_per_mm
            return round(size_mm, 1)
        except Exception:
            return 10.0

    def _detect_imprint(self, image: Any) -> Optional[str]:
        """
        Detect and read pill imprint.
        In production, this would use a trained OCR model.
        """
        # Placeholder - would use actual OCR in production
        # Return None to indicate no imprint detected
        return None

    def _detect_scoring(self, image: Any) -> str:
        """Detect scoring lines on pill."""
        return "none"  # Placeholder

    def _detect_coating(self, image: Any) -> bool:
        """Detect if pill has coating."""
        return False  # Placeholder

    def _detect_specks(self, image: Any) -> bool:
        """Detect if pill has colored specks."""
        return False  # Placeholder

    def _create_error_result(self, message: str) -> PillIdentificationResult:
        """Create an error result."""
        return PillIdentificationResult(
            identified=False,
            primary_match=None,
            alternative_matches=[],
            extracted_characteristics=PillCharacteristics(
                primary_color="unknown",
                secondary_color=None,
                shape="unknown",
                size_mm=0.0,
                imprint_front=None,
                imprint_back=None,
                scoring="none",
                coating=False,
                specks=False,
                confidence_scores={}
            ),
            warnings=[message],
            confidence=0.0
        )

    def search_by_characteristics(
        self,
        color: Optional[str] = None,
        shape: Optional[str] = None,
        imprint: Optional[str] = None,
        size_mm: Optional[float] = None
    ) -> List[PillMatch]:
        """
        Search for pills by manually entered characteristics.
        """
        characteristics = PillCharacteristics(
            primary_color=color or "white",
            secondary_color=None,
            shape=shape or "round",
            size_mm=size_mm or 10.0,
            imprint_front=imprint,
            imprint_back=None,
            scoring="none",
            coating=False,
            specks=False,
            confidence_scores={}
        )
        return self.database.search(characteristics)

    def dataset_status(self) -> Dict[str, Any]:
        """Expose database status for health/debug endpoints."""
        return self.database.stats()


# Singleton instance
_pill_service: Optional[PillIdentificationService] = None


def get_pill_service() -> PillIdentificationService:
    """Get or create the pill identification service singleton."""
    global _pill_service
    if _pill_service is None:
        configured_path = os.getenv("PILL_DATABASE_PATH")
        default_path = Path(__file__).resolve().parents[2] / "data" / "pills" / "pills_master.json"

        database_path: Optional[str] = None
        if configured_path and Path(configured_path).exists():
            database_path = configured_path
        elif default_path.exists():
            database_path = str(default_path)

        database = PillDatabase(database_path=database_path)
        _pill_service = PillIdentificationService(database=database)
        logger.info(
            "PillIdentificationService initialized (source=%s, count=%s)",
            database.source_path,
            len(database.pills),
        )
    return _pill_service


def result_to_dict(result: PillIdentificationResult) -> Dict[str, Any]:
    """Convert a PillIdentificationResult to a dictionary for API response."""
    return {
        "identified": result.identified,
        "primary_match": asdict(result.primary_match) if result.primary_match else None,
        "alternative_matches": [asdict(m) for m in result.alternative_matches],
        "extracted_characteristics": asdict(result.extracted_characteristics),
        "warnings": result.warnings,
        "confidence": result.confidence
    }

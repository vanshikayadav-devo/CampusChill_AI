"""
Test script to demonstrate cloud masking impact on NDVI calculations.

Run this to see side-by-side comparison of:
- NDVI without cloud masking (original)
- NDVI with cloud masking (improved)
- Cloud coverage statistics
"""

import ee
import json
from typing import Dict, Tuple

# Initialize Earth Engine
try:
    ee.Initialize()
except:
    ee.Authenticate()
    ee.Initialize()


def test_cloud_masking_impact(coords: list,
                              date_range: Tuple[str, str] = ('2024-01-01', '2024-12-31')) -> Dict:
    """
    Test cloud masking impact for a given location.

    Args:
        coords: [latitude, longitude]
        date_range: (start_date, end_date) tuple

    Returns:
        Comparison results showing impact of cloud masking
    """

    lat, lon = coords[0], coords[1]
    point = ee.Geometry.Point([lon, lat])
    roi = point.buffer(500)

    print(f"\n{'='*70}")
    print(f"CLOUD MASKING TEST - Location: ({lat:.4f}, {lon:.4f})")
    print(f"Date Range: {date_range[0]} to {date_range[1]}")
    print(f"{'='*70}")

    # Load Landsat 9 collection
    collection = ee.ImageCollection('LANDSAT/LC09/C02/T1_L2') \
        .filterBounds(roi) \
        .filterDate(date_range[0], date_range[1]) \
        .sort('CLOUD_COVER')

    # Get the least cloudy image
    image = collection.first()

    if image is None:
        return {"error": "No images found for this location and date range"}

    print(f"\nImage ID: {image.get('LANDSAT_ID').getInfo()}")
    print(f"Acquisition Date: {ee.Date(image.get('system:time_start')).format('YYYY-MM-DD').getInfo()}")
    print(f"Metadata Cloud Cover: {image.get('CLOUD_COVER').getInfo()}%")

    # =========================================================================
    # NDVI WITHOUT CLOUD MASKING (Original)
    # =========================================================================
    print(f"\n{'-'*70}")
    print("1. NDVI WITHOUT Cloud Masking (ORIGINAL)")
    print(f"{'-'*70}")

    nir_raw = image.select('SR_B5').float()
    red_raw = image.select('SR_B4').float()
    ndvi_raw = nir_raw.subtract(red_raw).divide(nir_raw.add(red_raw))

    stats_raw = ndvi_raw.reduceRegion(
        ee.Reducer.mean().combine(ee.Reducer.stdDev(), None, True),
        roi,
        30
    ).getInfo()

    print(f"  NDVI Mean:  {stats_raw.get('SR_B5_mean', 0):.4f}")
    print(f"  NDVI StdDev: {stats_raw.get('SR_B5_stdDev', 0):.4f}")
    print(f"  Issues: Clouds NOT masked, water NOT masked")

    # =========================================================================
    # NDVI WITH CLOUD MASKING (Improved)
    # =========================================================================
    print(f"\n{'-'*70}")
    print("2. NDVI WITH Cloud Masking (IMPROVED)")
    print(f"{'-'*70}")

    # Apply QA_PIXEL masking
    qa = image.select('QA_PIXEL')
    cloud_bit_mask = (1 << 3)      # Cloud bit
    shadow_bit_mask = (1 << 4)     # Shadow bit
    water_bit_mask = (1 << 7)      # Water bit

    qa_mask = qa.bitwiseAnd(cloud_bit_mask).eq(0) \
        .And(qa.bitwiseAnd(shadow_bit_mask).eq(0)) \
        .And(qa.bitwiseAnd(water_bit_mask).eq(0))

    nir_masked = image.select('SR_B5').float().updateMask(qa_mask)
    red_masked = image.select('SR_B4').float().updateMask(qa_mask)
    ndvi_masked = nir_masked.subtract(red_masked).divide(nir_masked.add(red_masked))

    stats_masked = ndvi_masked.reduceRegion(
        ee.Reducer.mean().combine(ee.Reducer.stdDev(), None, True),
        roi,
        30
    ).getInfo()

    print(f"  NDVI Mean:  {stats_masked.get('SR_B5_mean', 0):.4f}")
    print(f"  NDVI StdDev: {stats_masked.get('SR_B5_stdDev', 0):.4f}")
    print(f"  Improvements: Clouds masked, shadows masked, water masked")

    # =========================================================================
    # CLOUD COVERAGE ANALYSIS
    # =========================================================================
    print(f"\n{'-'*70}")
    print("3. CLOUD COVERAGE ANALYSIS")
    print(f"{'-'*70}")

    cloud_pixels = qa.bitwiseAnd(cloud_bit_mask).gt(0)
    shadow_pixels = qa.bitwiseAnd(shadow_bit_mask).gt(0)
    water_pixels = qa.bitwiseAnd(water_bit_mask).gt(0)

    cloud_count = cloud_pixels.reduceRegion(ee.Reducer.sum(), roi, 30).getInfo()
    shadow_count = shadow_pixels.reduceRegion(ee.Reducer.sum(), roi, 30).getInfo()
    water_count = water_pixels.reduceRegion(ee.Reducer.sum(), roi, 30).getInfo()
    total_count = ee.Image(1).reduceRegion(ee.Reducer.count(), roi, 30).getInfo()

    total_pixels = total_count.get('constant', 1)
    cloud_pct = (cloud_count.get('QA_PIXEL', 0) / total_pixels) * 100
    shadow_pct = (shadow_count.get('QA_PIXEL', 0) / total_pixels) * 100
    water_pct = (water_count.get('QA_PIXEL', 0) / total_pixels) * 100

    print(f"  Clouds:        {cloud_pct:.2f}%")
    print(f"  Shadows:       {shadow_pct:.2f}%")
    print(f"  Water:         {water_pct:.2f}%")
    print(f"  Clear Pixels:  {100 - cloud_pct - shadow_pct - water_pct:.2f}%")

    # =========================================================================
    # IMPACT ANALYSIS
    # =========================================================================
    print(f"\n{'-'*70}")
    print("4. IMPACT ON ANALYSIS")
    print(f"{'-'*70}")

    ndvi_diff = abs(stats_raw.get('SR_B5_mean', 0) - stats_masked.get('SR_B5_mean', 0))

    print(f"  NDVI Difference: {ndvi_diff:.4f}")

    if cloud_pct > 20:
        print(f"  WARNING: {cloud_pct:.1f}% cloud coverage - results may be unreliable")
    elif cloud_pct > 10:
        print(f"  CAUTION: {cloud_pct:.1f}% cloud coverage - consider multiple dates")
    else:
        print(f"  GOOD: {cloud_pct:.1f}% cloud coverage - results reliable")

    if ndvi_diff > 0.05:
        print(f"  IMPACT: HIGH - Cloud masking makes {ndvi_diff*100:.1f}% difference")
    elif ndvi_diff > 0.02:
        print(f"  IMPACT: MODERATE - Cloud masking makes {ndvi_diff*100:.1f}% difference")
    else:
        print(f"  IMPACT: LOW - Cloud masking makes {ndvi_diff*100:.1f}% difference")

    # =========================================================================
    # RECOMMENDATIONS
    # =========================================================================
    print(f"\n{'-'*70}")
    print("5. RECOMMENDATIONS")
    print(f"{'-'*70}")

    if cloud_pct > 50:
        print("  REJECTED: Too many clouds, use different acquisition date")
    elif cloud_pct > 30:
        print("  CAUTION: Consider averaging multiple scenes")
    elif cloud_pct > 20:
        print("  OK: Use with cloud masking applied")
    else:
        print("  EXCELLENT: Safe to use")

    if cloud_pct > 0:
        print(f"  REQUIRED: Apply QA_PIXEL masking (removes {cloud_pct:.1f}% of pixels)")

    return {
        "location": {"latitude": lat, "longitude": lon},
        "cloud_coverage": {
            "clouds_percent": round(cloud_pct, 2),
            "shadows_percent": round(shadow_pct, 2),
            "water_percent": round(water_pct, 2),
            "clear_pixels_percent": round(100 - cloud_pct - shadow_pct - water_pct, 2)
        },
        "ndvi_comparison": {
            "without_masking_mean": round(stats_raw.get('SR_B5_mean', 0), 4),
            "with_masking_mean": round(stats_masked.get('SR_B5_mean', 0), 4),
            "difference": round(ndvi_diff, 4)
        },
        "recommendation": "Apply cloud masking" if cloud_pct > 0 else "Data is clean"
    }


if __name__ == "__main__":
    print("\n" + "="*70)
    print("CLOUD MASKING IMPACT TEST")
    print("="*70)

    # Test locations
    test_locations = {
        "IIT Delhi": [28.5921, 77.1900],
        "MIT": [42.3601, -71.0589],
        "Stanford": [37.4275, -122.1697],
    }

    results = {}

    for college, coords in test_locations.items():
        try:
            result = test_cloud_masking_impact(coords)
            results[college] = result
            print()
        except Exception as e:
            print(f"\nError testing {college}: {str(e)}")
            results[college] = {"error": str(e)}

    # Print summary
    print("\n" + "="*70)
    print("SUMMARY OF ALL TESTS")
    print("="*70)
    print(json.dumps(results, indent=2))

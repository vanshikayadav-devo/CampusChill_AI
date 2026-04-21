"""
Improved NDVI and LSTT calculation with proper cloud masking
for both Landsat and Sentinel-2 data.

Add these functions to campus_thermal_audit.py to replace the basic versions.
"""

import ee


def calculate_ndvi_landsat_masked(image: ee.Image) -> ee.Image:
    """
    Calculate NDVI with Landsat Collection 2 cloud masking.

    Uses QA_PIXEL band to mask:
    - Clouds (all confidence levels)
    - Cloud shadows
    - Water bodies

    Args:
        image: Landsat 8/9 Collection 2 Level 2 image

    Returns:
        NDVI image with clouds/shadows/water masked
    """
    # Landsat Collection 2 QA_PIXEL bit flags
    # Bit 3: Cloud (0=not cloud, 1=cloud)
    # Bit 4: Cloud confidence (0-3)
    # Bit 5: Cloud shadow
    # Bit 7: Water

    qa = image.select('QA_PIXEL')

    # Create masks (1 = valid, 0 = mask out)
    # Clear = not cloud, not shadow, not water

    # Bit 3 = cloud, Bit 4-5 = cloud confidence (we want 0, lowest confidence or no cloud)
    # Actually for Collection 2: bit 3=cloud, bit 4-5=cloud confidence
    # We want to keep only clear pixels

    # Better approach: mask OUT the bad pixels
    # Cloud confidence high (bits 4-5 = 11 binary = 3)
    cloud_bit_mask = (1 << 3)  # Bit 3 is cloud
    shadow_bit_mask = (1 << 4)  # Bit 4 is cloud shadow
    water_bit_mask = (1 << 7)   # Bit 7 is water

    # Quality mask: keep only pixels where cloud, shadow, water bits are 0
    qa_mask = qa.bitwiseAnd(cloud_bit_mask).eq(0) \
        .And(qa.bitwiseAnd(shadow_bit_mask).eq(0)) \
        .And(qa.bitwiseAnd(water_bit_mask).eq(0))

    # Calculate NDVI
    nir = image.select('SR_B5').float()
    red = image.select('SR_B4').float()

    ndvi = nir.subtract(red).divide(nir.add(red)).rename('NDVI')

    # Apply mask: set masked pixels to 0
    ndvi_masked = ndvi.updateMask(qa_mask)

    return ndvi_masked


def calculate_ndvi_sentinel2_masked(image: ee.Image) -> ee.Image:
    """
    Calculate NDVI with Sentinel-2 cloud masking.

    Uses SCL (Scene Classification Layer) to mask:
    - Clouds (medium & high probability)
    - Cloud shadows
    - Water
    - Snow/ice
    - Cirrus

    SCL Classes:
    0 = No Data
    1 = Saturated/Defective
    2 = Dark Area Pixels
    3 = Cloud Shadows
    4 = Vegetation
    5 = Not Vegetated
    6 = Water
    7 = Unclassified
    8 = Cloud Medium Probability
    9 = Cloud High Probability
    10 = Thin Cirrus
    11 = Snow/Ice

    Args:
        image: Sentinel-2 L2A image

    Returns:
        NDVI image with clouds/shadows/water masked
    """
    scl = image.select('SCL')

    # Keep only these classes
    # 4=Vegetation, 5=Not Vegetated (valid land)
    # Mask out: 0(nodata), 1(defective), 2(dark), 3(shadow),
    #           6(water), 8(cloud med), 9(cloud high), 10(cirrus), 11(snow)
    valid_scl = scl.eq(4).Or(scl.eq(5))

    # Calculate NDVI (B8=NIR, B4=Red)
    nir = image.select('B8').float()
    red = image.select('B4').float()

    ndvi = nir.subtract(red).divide(nir.add(red)).rename('NDVI')

    # Apply SCL mask
    ndvi_masked = ndvi.updateMask(valid_scl)

    return ndvi_masked


def calculate_ndvi_with_cloud_detection(image: ee.Image,
                                        ndvi_threshold: float = 0.4) -> ee.Image:
    """
    Calculate NDVI with additional NDVI-based cloud detection.

    Some clouds have NDVI characteristics similar to water or snow.
    This provides a secondary filter using NDVI threshold.

    Args:
        image: Landsat or Sentinel-2 image (must already have QA_PIXEL or SCL applied)
        ndvi_threshold: Keep only NDVI > this value (typically 0.3-0.5)
                       Clouds often have NDVI < 0.3

    Returns:
        NDVI image with cloud-like pixels removed
    """
    # First apply standard masking
    if image.bandNames().contains('QA_PIXEL').getInfo():
        # Landsat
        ndvi = calculate_ndvi_landsat_masked(image)
    elif image.bandNames().contains('SCL').getInfo():
        # Sentinel-2
        ndvi = calculate_ndvi_sentinel2_masked(image)
    else:
        # Fallback: no masking
        nir = image.select('SR_B5').float() if image.bandNames().contains('SR_B5').getInfo() else image.select('B8').float()
        red = image.select('SR_B4').float() if image.bandNames().contains('SR_B4').getInfo() else image.select('B4').float()
        ndvi = nir.subtract(red).divide(nir.add(red)).rename('NDVI')

    # Additional filter: clouds often have low NDVI
    ndvi_cloud_mask = ndvi.lt(ndvi_threshold)
    ndvi_filtered = ndvi.updateMask(ndvi_cloud_mask.eq(0))  # Keep NDVI >= threshold

    return ndvi_filtered


def calculate_lst_landsat_masked(image: ee.Image) -> ee.Image:
    """
    Calculate LST with Landsat cloud masking.

    Clouds significantly affect thermal band measurements.
    Must mask clouds before LST calculation.

    Args:
        image: Landsat 8/9 Collection 2 Level 2 image

    Returns:
        LST image in Kelvin with clouds masked
    """
    qa = image.select('QA_PIXEL')

    # Mask clouds and shadows
    cloud_bit_mask = (1 << 3)
    shadow_bit_mask = (1 << 4)

    qa_mask = qa.bitwiseAnd(cloud_bit_mask).eq(0) \
        .And(qa.bitwiseAnd(shadow_bit_mask).eq(0))

    # Get thermal band
    lst = image.select('ST_B10').float().divide(1000).rename('LST')

    # Apply mask
    lst_masked = lst.updateMask(qa_mask)

    return lst_masked


def get_cloud_coverage_percent(image: ee.Image, roi: ee.Geometry) -> float:
    """
    Calculate percentage of image covered by clouds.

    Useful for filtering out too-cloudy scenes before processing.

    Args:
        image: Landsat or Sentinel-2 image
        roi: Region of interest

    Returns:
        Percentage of pixels masked as cloud (0-100)
    """
    try:
        qa = image.select('QA_PIXEL')
        cloud_bit_mask = (1 << 3)
        cloud_pixels = qa.bitwiseAnd(cloud_bit_mask).gt(0)
    except:
        # Sentinel-2
        try:
            scl = image.select('SCL')
            cloud_pixels = scl.eq(8).Or(scl.eq(9)).Or(scl.eq(10))  # Med, High, Cirrus
        except:
            return 0.0

    cloud_count = cloud_pixels.reduceRegion(
        ee.Reducer.sum(),
        roi,
        30
    ).getInfo()

    total_count = ee.Image(1).reduceRegion(
        ee.Reducer.count(),
        roi,
        30
    ).getInfo()

    cloud_pixels_count = cloud_count.get(list(cloud_count.keys())[0] if cloud_count else 'constant', 0)
    total_pixels = total_count.get('constant', 1)

    if total_pixels == 0:
        return 0.0

    return (cloud_pixels_count / total_pixels) * 100


def filter_collection_by_cloud_coverage(collection: ee.ImageCollection,
                                       roi: ee.Geometry,
                                       max_cloud_percent: float = 20.0) -> ee.ImageCollection:
    """
    Filter image collection to only include images with acceptable cloud coverage.

    Args:
        collection: Earth Engine ImageCollection
        roi: Region of interest
        max_cloud_percent: Maximum acceptable cloud coverage (default: 20%)

    Returns:
        Filtered ImageCollection with only clear images
    """
    def cloud_mask_fn(image):
        cloud_pct = get_cloud_coverage_percent(image, roi)
        return image.set('cloud_coverage_calc', cloud_pct)

    # Add cloud coverage property
    collection_with_coverage = collection.map(cloud_mask_fn)

    # Filter by cloud coverage
    filtered = collection_with_coverage.filter(
        ee.Filter.lte('cloud_coverage_calc', max_cloud_percent)
    )

    return filtered


# ============================================================================
# INTEGRATION GUIDE
# ============================================================================
"""
HOW TO USE IN YOUR get_campus_audit() FUNCTION:
================================================

Instead of:
    col_2026 = ee.ImageCollection('LANDSAT/LC09/C02/T1_L2') \
        .filterBounds(roi) \
        .filterDate('2026-01-01', '2026-12-31') \
        .sort('CLOUD_COVER') \
        .first()

    ndvi_2026 = calculate_ndvi(col_2026)

Use:
    col_2026 = ee.ImageCollection('LANDSAT/LC09/C02/T1_L2') \
        .filterBounds(roi) \
        .filterDate('2026-01-01', '2026-12-31') \
        .filter(ee.Filter.lte('CLOUD_COVER', 20)) \
        .sort('CLOUD_COVER') \
        .first()

    ndvi_2026 = calculate_ndvi_landsat_masked(col_2026)


BENEFITS:
=========
- Removes cloudy pixels from NDVI calculation
- More accurate vegetation loss estimates
- Prevents false LST measurements
- Works with both Landsat AND Sentinel-2
- Cloud coverage statistics available


CLOUD COVERAGE REFERENCE:
=========================
< 10%: Excellent (clear sky)
10-20%: Good
20-30%: Acceptable
30-50%: Poor
> 50%: Unsuitable for analysis
"""

"""
Campus Thermal Audit Tool
Analyzes thermal characteristics of college campuses using Landsat 9 data
Calculates NDVI, LST, tree loss, and energy impact estimates
"""

import ee
import geemap
import json
from datetime import datetime
from typing import Union, Dict, List


def get_campus_audit(coords: Union[List[float], Dict[str, float]]) -> Dict:
    """
    Performs thermal audit on a campus area using Landsat satellite data.

    Fetches Landsat 9 Collection 2 Level 2 data and compares with 2021 baseline
    to calculate vegetation loss, heat increase, and energy impact.

    Args:
        coords: Either [latitude, longitude] or {'lat': lat, 'lon': lon}
                Example: [40.8075, -74.5125] for Columbia University

    Returns:
        Dict with keys:
            - Location: coordinates
            - Audit_Date: ISO timestamp
            - 2026_Data: NDVI and LST means for 2026
            - 2021_Data: NDVI and LST means for 2021
            - Tree_Loss_Percentage: % of area with vegetation loss
            - Heat_Score: 0-100 scale indicating temperature increase
            - Energy_Loss_Estimate: % estimated increase in cooling energy demand
            - Recommendations: actionable suggestions based on audit results
    """

    # Initialize Earth Engine
    try:
        ee.Initialize()
    except ee.EEException:
        print("Please authenticate Earth Engine:")
        ee.Authenticate()
        ee.Initialize()

    # Parse coordinates
    if isinstance(coords, dict):
        lat, lon = coords['lat'], coords['lon']
    else:
        lat, lon = coords[0], coords[1]

    # Create region of interest (500m buffer around point)
    point = ee.Geometry.Point([lon, lat])
    roi = point.buffer(500)

    # ===== 2026 Data Processing =====
    col_2026 = ee.ImageCollection('LANDSAT/LC09/C02/T1_L2') \
        .filterBounds(roi) \
        .filterDate('2026-01-01', '2026-12-31') \
        .sort('CLOUD_COVER') \
        .first()

    if col_2026 is None:
        return {
            "error": "No Landsat 9 data available for 2026 at this location",
            "Location": {"latitude": lat, "longitude": lon},
            "Heat_Score": None,
            "Energy_Loss_Estimate": None
        }

    # Calculate indices for 2026
    ndvi_2026 = calculate_ndvi(col_2026)
    lst_2026 = calculate_lst(col_2026)

    # ===== 2021 Data Processing =====
    # Use Landsat 8 for 2021 (Landsat 9 launched in September 2021)
    col_2021 = ee.ImageCollection('LANDSAT/LC08/C02/T1_L2') \
        .filterBounds(roi) \
        .filterDate('2021-06-01', '2021-12-31') \
        .sort('CLOUD_COVER') \
        .first()

    if col_2021 is None:
        return {
            "error": "No Landsat data available for 2021 baseline",
            "Location": {"latitude": lat, "longitude": lon},
            "Heat_Score": None,
            "Energy_Loss_Estimate": None
        }

    ndvi_2021 = calculate_ndvi(col_2021)
    lst_2021 = calculate_lst(col_2021)

    # ===== Calculate Metrics =====
    tree_loss = calculate_tree_loss(ndvi_2021, ndvi_2026, roi)
    heat_score = calculate_heat_score(lst_2021, lst_2026, roi)
    energy_loss_estimate = estimate_energy_loss(tree_loss, heat_score)

    # Get actual values for reporting
    ndvi_2021_mean = ndvi_2021.reduceRegion(ee.Reducer.mean(), roi, 30).getInfo()
    ndvi_2026_mean = ndvi_2026.reduceRegion(ee.Reducer.mean(), roi, 30).getInfo()
    lst_2021_mean = lst_2021.reduceRegion(ee.Reducer.mean(), roi, 30).getInfo()
    lst_2026_mean = lst_2026.reduceRegion(ee.Reducer.mean(), roi, 30).getInfo()

    result = {
        "Location": {"latitude": lat, "longitude": lon},
        "Audit_Date": datetime.now().isoformat(),
        "2026_Data": {
            "Average_NDVI": round(ndvi_2026_mean.get('NDVI', 0), 3),
            "Average_LST_Kelvin": round(lst_2026_mean.get('LST', 0), 2),
            "Average_LST_Celsius": round(lst_2026_mean.get('LST', 273.15) - 273.15, 2)
        },
        "2021_Data": {
            "Average_NDVI": round(ndvi_2021_mean.get('NDVI', 0), 3),
            "Average_LST_Kelvin": round(lst_2021_mean.get('LST', 0), 2),
            "Average_LST_Celsius": round(lst_2021_mean.get('LST', 273.15) - 273.15, 2)
        },
        "Vegetation_Change": {
            "NDVI_Difference": round(ndvi_2026_mean.get('NDVI', 0) - ndvi_2021_mean.get('NDVI', 0), 3),
            "Tree_Loss_Percentage": round(tree_loss, 2)
        },
        "Temperature_Change": {
            "LST_Difference_Kelvin": round(lst_2026_mean.get('LST', 0) - lst_2021_mean.get('LST', 0), 2),
            "LST_Difference_Celsius": round((lst_2026_mean.get('LST', 0) - lst_2021_mean.get('LST', 0)), 2),
            "Heat_Score": round(heat_score, 2)  # 0-100 scale
        },
        "Energy_Impact": {
            "Energy_Loss_Estimate_Percent": round(energy_loss_estimate, 2),
            "Estimated_HVAC_Increase_kWh_Annual": estimate_hvac_increase(energy_loss_estimate, 50000)
        },
        "Recommendations": generate_recommendations(heat_score, tree_loss)
    }

    return result


def calculate_ndvi(image: ee.Image) -> ee.Image:
    """
    Calculate Normalized Difference Vegetation Index (NDVI).

    NDVI = (NIR - Red) / (NIR + Red)
    Range: -1 to 1, higher values indicate more vegetation

    Args:
        image: Landsat 8/9 image

    Returns:
        NDVI image
    """
    nir = image.select('SR_B5').float()  # Near Infrared
    red = image.select('SR_B4').float()  # Red

    ndvi = nir.subtract(red).divide(nir.add(red)).rename('NDVI')
    return ndvi


def calculate_lst(image: ee.Image) -> ee.Image:
    """
    Calculate Land Surface Temperature (LST) from thermal band.

    Uses Landsat Collection 2 Level 2 data which provides temperature
    in units of 0.0001 K, already radiometrically corrected.

    Args:
        image: Landsat 8/9 Collection 2 Level 2 image

    Returns:
        LST image in Kelvin
    """
    # ST_B10 is the thermal infrared band already in Kelvin*10000
    lst = image.select('ST_B10').float().rename('LST')

    # Convert from 0.0001 K units to Kelvin
    lst = lst.divide(1000)

    return lst


def calculate_tree_loss(ndvi_2021: ee.Image, ndvi_2026: ee.Image, roi: ee.Geometry) -> float:
    """
    Calculate percentage of area with significant vegetation loss (tree loss).

    Identifies pixels where NDVI decreased by >0.1 (indicating vegetation loss).

    Args:
        ndvi_2021: NDVI image for 2021
        ndvi_2026: NDVI image for 2026
        roi: Region of interest geometry

    Returns:
        Percentage of area with tree loss (0-100)
    """
    # Create mask for significant NDVI decrease
    ndvi_decrease = ndvi_2021.subtract(ndvi_2026)
    loss_threshold = 0.1  # Significant vegetation loss threshold
    loss_mask = ndvi_decrease.gt(loss_threshold)

    # Count pixels with loss
    loss_count = loss_mask.reduceRegion(
        ee.Reducer.sum(),
        roi,
        30  # Landsat resolution is 30m
    ).getInfo()

    # Total valid pixels
    total_count = ee.Image(1).reduceRegion(
        ee.Reducer.count(),
        roi,
        30
    ).getInfo()

    loss_pixels = loss_count.get('NDVI', 0)
    total_pixels = total_count.get('constant', 1)

    if total_pixels == 0:
        return 0.0

    tree_loss_pct = (loss_pixels / total_pixels) * 100
    return max(0.0, min(100.0, tree_loss_pct))


def calculate_heat_score(lst_2021: ee.Image, lst_2026: ee.Image, roi: ee.Geometry) -> float:
    """
    Calculate heat score based on land surface temperature increase.

    Normalizes temperature difference to 0-100 scale.
    - 0 points: No temperature change
    - 100 points: >5K temperature increase (severe heat stress)

    Args:
        lst_2021: LST image for 2021 baseline
        lst_2026: LST image for 2026
        roi: Region of interest geometry

    Returns:
        Heat score (0-100 scale)
    """
    # Calculate temperature difference
    temp_diff = lst_2026.subtract(lst_2021)

    # Get mean temperature difference
    mean_diff_result = temp_diff.reduceRegion(
        ee.Reducer.mean(),
        roi,
        30
    ).getInfo()

    diff_value = mean_diff_result.get('LST', 0)

    # Normalize to 0-100 scale
    # Each 5K = 50 points; values >5K cap at 100
    heat_score = (diff_value / 5.0) * 50.0
    heat_score = max(0.0, min(100.0, heat_score))

    return heat_score


def estimate_energy_loss(tree_loss: float, heat_score: float) -> float:
    """
    Estimate annual energy loss as percentage increase in HVAC demand.

    Factors considered:
    - Tree loss reduces natural shading → increased cooling load
    - Heat increase directly increases cooling and HVAC demands

    Formula:
        Energy Loss = (Tree Loss * 0.5) + (Heat Score / 50 * 5)

    Args:
        tree_loss: Percentage of area with tree loss (0-100)
        heat_score: Heat score (0-100)

    Returns:
        Estimated energy loss as percentage (0-100)
    """
    # Each 1% tree loss ≈ 0.5% additional cooling energy
    tree_impact = tree_loss * 0.5

    # Heat score: score of 50 (2.5K increase) = ~5% energy increase
    heat_impact = (heat_score / 50.0) * 5.0

    total_loss = tree_impact + heat_impact
    return max(0.0, min(100.0, total_loss))


def estimate_hvac_increase(energy_loss_percent: float, baseline_consumption_kwh: float) -> float:
    """
    Estimate annual HVAC energy increase in kWh.

    Args:
        energy_loss_percent: Energy loss percentage
        baseline_consumption_kwh: Baseline annual consumption (default ~50,000 kWh for typical college)

    Returns:
        Estimated annual increase in kWh
    """
    return baseline_consumption_kwh * (energy_loss_percent / 100.0)


def generate_recommendations(heat_score: float, tree_loss: float) -> List[str]:
    """
    Generate actionable recommendations based on audit results.

    Args:
        heat_score: Heat score (0-100)
        tree_loss: Tree loss percentage (0-100)

    Returns:
        List of recommendation strings
    """
    recommendations = []

    # Heat-based recommendations
    if heat_score > 70:
        recommendations.append(
            "🔴 URGENT: Severe heat stress detected (score {:.0f}/100). "
            "Implement immediate cooling: reflective roofing, shade structures, "
            "water features. Estimated cooling cost increase: major."
            .format(heat_score)
        )
    elif heat_score > 50:
        recommendations.append(
            "🟠 Moderate heat increase detected (score {:.0f}/100). "
            "Consider green roofs, permeable pavements, campus shade trees."
            .format(heat_score)
        )
    elif heat_score > 25:
        recommendations.append(
            "🟡 Minor heat increase (score {:.0f}/100). "
            "Monitor trends; preventive cooling measures recommended."
            .format(heat_score)
        )

    # Vegetation-based recommendations
    if tree_loss > 30:
        recommendations.append(
            "🔴 CRITICAL tree loss ({:.1f}%). "
            "Launch immediate reforestation: plant native shade species, "
            "prioritize high-traffic/high-heat areas."
            .format(tree_loss)
        )
    elif tree_loss > 15:
        recommendations.append(
            "🟠 Significant vegetation loss ({:.1f}%). "
            "Accelerate tree planting initiative. Consider 5-year replacement target."
            .format(tree_loss)
        )
    elif tree_loss > 5:
        recommendations.append(
            "🟡 Moderate vegetation loss ({:.1f}%). "
            "Increase tree planting rates to offset losses."
            .format(tree_loss)
        )

    # Positive case
    if heat_score < 25 and tree_loss < 5:
        recommendations.append(
            "✅ Campus thermal profile is stable. Maintain current "
            "green infrastructure and cooling practices."
        )

    # Cost optimization
    if heat_score > 40 or tree_loss > 10:
        recommendations.append(
            "💡 Potential savings: Green infrastructure investments may reduce "
            "HVAC costs by 5-15% over 5-10 years."
        )

    return recommendations if recommendations else ["No significant issues detected."]


def calculate_cooling_cost(
    delta_t: float,
    building_stories: int = 8,
    cooling_coefficient: float = 0.04,
    building_area_sqm: float = 5000.0,
    base_cooling_load_kwh_per_sqm: float = 50.0,
    electricity_rate_inr_per_kwh: float = 7.5,
    operating_hours_per_year: int = 8760
) -> Dict:
    """
    Calculate extra electricity cost due to temperature difference between
    green areas and buildings using cooling load formula.

    Formula:
        Extra Energy = Building Area × Base Load × Cooling Coefficient × ΔT
        Extra Cost = Extra Energy × Electricity Rate

    Args:
        delta_t: Temperature difference between green areas and buildings (°C)
                 Positive value indicates buildings are hotter
        building_stories: Number of building stories (default: 8)
        cooling_coefficient: % energy increase per °C (default: 0.04 = 4%)
        building_area_sqm: Floor area of building in sq meters (default: 5000)
        base_cooling_load_kwh_per_sqm: Base annual cooling load in kWh per sq meter
                                       (default: 50 kWh/m²/year - typical for India)
        electricity_rate_inr_per_kwh: Electricity cost in ₹ per kWh
                                      (default: 7.5 ₹/kWh - typical for Indian colleges)
        operating_hours_per_year: Annual HVAC operating hours (default: 8760 = 365 days × 24h)

    Returns:
        Dict with:
            - delta_t: Input temperature difference
            - building_stories: Number of stories
            - building_area_sqm: Total building area
            - base_cooling_load_kwh_year: Annual base cooling load (kWh)
            - extra_cooling_load_kwh_year: Additional cooling load due to ΔT
            - extra_cooling_load_percent: Extra load as % of base load
            - extra_electricity_cost_inr_year: Annual extra cost in ₹
            - extra_electricity_cost_inr_month: Monthly extra cost in ₹
            - daily_cost_increase_inr: Daily extra cost in ₹
            - 5year_cumulative_cost_inr: 5-year cumulative extra cost
            - equivalent_trees_needed: Trees needed to offset the heat (1 tree ≈ ₹500-1000/year in cooling)
            - payback_period_trees_years: Years to plant trees vs pay cooling costs

    Example:
        >>> result = calculate_cooling_cost(delta_t=3.5, building_stories=8)
        >>> print(f"₹{result['extra_electricity_cost_inr_year']:,.0f} extra per year")
    """

    # Validate inputs
    if delta_t < 0:
        raise ValueError("Temperature difference must be positive (buildings hotter than green areas)")

    # Calculate base annual cooling load for the entire building
    base_cooling_load_kwh_year = building_area_sqm * base_cooling_load_kwh_per_sqm

    # Extra cooling load due to temperature difference
    # Formula: Extra Load = Base Load × Cooling Coefficient × ΔT
    # where cooling coefficient = 0.04 = 4% increase per °C
    extra_cooling_load_kwh_year = (
        base_cooling_load_kwh_year *
        cooling_coefficient *
        delta_t
    )

    # Calculate extra cost
    extra_electricity_cost_inr_year = extra_cooling_load_kwh_year * electricity_rate_inr_per_kwh

    # Derived metrics
    extra_cooling_load_percent = (extra_cooling_load_kwh_year / base_cooling_load_kwh_year) * 100
    extra_electricity_cost_inr_month = extra_electricity_cost_inr_year / 12
    daily_cost_increase_inr = extra_electricity_cost_inr_year / 365
    cumulative_5year_inr = extra_electricity_cost_inr_year * 5

    # Tree offset calculation
    # 1 mature tree saves ~₹500-1000/year in cooling costs (conservative: ₹750/year)
    # 1 tree cools ~5-10°C locally (conservative: 7°C)
    cost_per_tree_per_year_inr = 750
    trees_needed = max(1, round(extra_electricity_cost_inr_year / cost_per_tree_per_year_inr))

    # Payback analysis: how many trees to plant instead of paying?
    total_cost_5years = cumulative_5year_inr
    tree_cost_per_unit_inr = 500  # ₹500 per tree (planting + maintenance)
    payback_trees = round(total_cost_5years / tree_cost_per_unit_inr)

    return {
        "Temperature_Analysis": {
            "delta_t_celsius": delta_t,
            "building_stories": building_stories,
            "building_area_sqm": building_area_sqm,
            "building_area_sqft": round(building_area_sqm * 10.764, 0)
        },
        "Cooling_Load_Analysis": {
            "base_cooling_load_kwh_year": round(base_cooling_load_kwh_year, 2),
            "extra_cooling_load_kwh_year": round(extra_cooling_load_kwh_year, 2),
            "extra_cooling_load_percent": round(extra_cooling_load_percent, 2),
            "cooling_coefficient": cooling_coefficient
        },
        "Annual_Cost_Impact": {
            "extra_electricity_cost_inr_year": round(extra_electricity_cost_inr_year, 2),
            "extra_electricity_cost_inr_month": round(extra_electricity_cost_inr_month, 2),
            "daily_cost_increase_inr": round(daily_cost_increase_inr, 2),
            "electricity_rate_inr_per_kwh": electricity_rate_inr_per_kwh
        },
        "Multi_Year_Impact": {
            "cumulative_cost_5years_inr": round(cumulative_5year_inr, 2),
            "cumulative_cost_10years_inr": round(extra_electricity_cost_inr_year * 10, 2),
            "annual_cost_increase_percent": round(
                (extra_electricity_cost_inr_year / (base_cooling_load_kwh_year * electricity_rate_inr_per_kwh)) * 100,
                2
            )
        },
        "Green_Infrastructure_Solution": {
            "trees_needed_to_offset": trees_needed,
            "cost_savings_per_tree_per_year_inr": cost_per_tree_per_year_inr,
            "total_tree_cost_inr_5years": round(trees_needed * tree_cost_per_unit_inr * 5, 2),
            "net_savings_trees_vs_cooling_5years_inr": round(
                cumulative_5year_inr - (trees_needed * tree_cost_per_unit_inr * 5),
                2
            ),
            "payback_years_with_trees": round((trees_needed * tree_cost_per_unit_inr) / extra_electricity_cost_inr_year, 2)
        },
        "Summary": {
            "warning": f"⚠️  Every 1°C temperature increase costs ₹{extra_electricity_cost_inr_year / delta_t:,.0f}/year",
            "recommendation": f"Plant {trees_needed} trees to offset {delta_t}°C heat difference",
            "roi_message": f"₹{trees_needed * tree_cost_per_unit_inr:,.0f} tree investment saves ₹{cumulative_5year_inr:,.0f} in 5 years"
        }
    }


if __name__ == "__main__":
    # Example 1: Campus Thermal Audit (Satellite Analysis)
    harvard_coords = [42.3747, -71.1175]

    print("🏫 Campus Thermal Audit Tool")
    print("=" * 80)
    print(f"\n📍 Analyzing: {harvard_coords} (Harvard University)")
    print("Fetching Landsat 9 satellite data...")

    result = get_campus_audit(harvard_coords)
    print("\n--- Thermal Audit Results ---")
    print(json.dumps(result, indent=2))

    # Example 2: Cooling Cost Analysis for 8-Story Building
    print("\n" + "=" * 80)
    print("\n🏢 COOLING COST ANALYSIS - 8 Story Building")
    print("=" * 80)

    # Scenario: 3.5°C difference between green areas and buildings
    delta_t = 3.5
    cost_result = calculate_cooling_cost(
        delta_t=delta_t,
        building_stories=8,
        cooling_coefficient=0.04,  # 4% increase per °C
        building_area_sqm=5000,
        electricity_rate_inr_per_kwh=7.5
    )

    print(f"\n📊 Temperature Difference (ΔT): {delta_t}°C")
    print(f"📍 Building: {cost_result['Temperature_Analysis']['building_stories']}-story, "
          f"{cost_result['Temperature_Analysis']['building_area_sqm']} m²")
    print(f"\n💡 Annual Extra Cooling Load: {cost_result['Cooling_Load_Analysis']['extra_cooling_load_kwh_year']:,.0f} kWh/year")
    print(f"💰 Annual Extra Cost: ₹{cost_result['Annual_Cost_Impact']['extra_electricity_cost_inr_year']:,.0f}")
    print(f"   └─ Monthly: ₹{cost_result['Annual_Cost_Impact']['extra_electricity_cost_inr_month']:,.0f}")
    print(f"   └─ Daily: ₹{cost_result['Annual_Cost_Impact']['daily_cost_increase_inr']:,.0f}")
    print(f"\n📈 5-Year Cumulative Cost: ₹{cost_result['Multi_Year_Impact']['cumulative_cost_5years_inr']:,.0f}")
    print(f"📈 10-Year Cumulative Cost: ₹{cost_result['Multi_Year_Impact']['cumulative_cost_10years_inr']:,.0f}")
    print(f"\n🌳 Solution: Plant {cost_result['Green_Infrastructure_Solution']['trees_needed_to_offset']} trees")
    print(f"   └─ 5-Year Tree Cost: ₹{cost_result['Green_Infrastructure_Solution']['total_tree_cost_inr_5years']:,.0f}")
    print(f"   └─ Net Savings vs Cooling: ₹{cost_result['Green_Infrastructure_Solution']['net_savings_trees_vs_cooling_5years_inr']:,.0f}")
    print(f"\n💚 {cost_result['Summary']['roi_message']}")

    # Show detailed breakdown
    print("\n--- Full Cost Breakdown ---")
    print(json.dumps(cost_result, indent=2))

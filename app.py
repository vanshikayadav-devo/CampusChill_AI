"""
Flask API for Campus Thermal Audit Tool
Endpoint: /audit - takes college name, returns thermal analysis
"""

from flask import Flask, request, jsonify
from flask_cors import CORS
from geopy.geocoders import Nominatim
from geopy.exc import GeocoderTimedOut, GeocoderServiceError
import ee
import logging
from datetime import datetime
from campus_thermal_audit import get_campus_audit, calculate_cooling_cost

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Initialize Flask app
app = Flask(__name__)
CORS(app)  # Enable CORS for all routes

# Initialize geocoder
geocoder = Nominatim(user_agent="campus_thermal_audit")

# Initialize Earth Engine (do this once at startup)
try:
    ee.Initialize()
    logger.info("✅ Earth Engine initialized successfully")
except ee.EEException:
    logger.warning("⚠️  Earth Engine not authenticated. First /audit call will prompt authentication.")


@app.route('/health', methods=['GET'])
def health_check():
    """Health check endpoint"""
    return jsonify({
        "status": "healthy",
        "timestamp": datetime.now().isoformat(),
        "service": "Campus Thermal Audit API"
    }), 200


@app.route('/audit', methods=['POST', 'GET'])
def audit_college():
    """
    Thermal audit endpoint for colleges.

    POST/GET Parameters:
        - college_name (required): Name of the college
                                 Examples: "IIT Delhi", "MIT", "Harvard University"
        - include_cooling_cost (optional): Include cooling cost analysis (default: true)
        - delta_t (optional): Temperature difference for cooling cost (default: auto-calculated)
        - building_area_sqm (optional): Building area in sq meters (default: 5000)

    Returns:
        JSON object with:
            - college_name: Name provided
            - coordinates: [lat, lon]
            - thermal_audit: Complete audit results
            - cooling_cost_analysis: (optional) Extra electricity cost
            - status: success/error

    Examples:
        POST /audit
        {
            "college_name": "IIT Delhi",
            "include_cooling_cost": true
        }

        GET /audit?college_name=MIT&include_cooling_cost=true
    """

    try:
        # Get parameters from POST JSON or GET query string
        if request.method == 'POST':
            data = request.get_json() or {}
            college_name = data.get('college_name', '').strip()
            include_cooling_cost = data.get('include_cooling_cost', True)
            delta_t = data.get('delta_t')
            building_area_sqm = data.get('building_area_sqm', 5000)
        else:  # GET request
            college_name = request.args.get('college_name', '').strip()
            include_cooling_cost = request.args.get('include_cooling_cost', 'true').lower() == 'true'
            delta_t = request.args.get('delta_t', type=float)
            building_area_sqm = request.args.get('building_area_sqm', 5000, type=float)

        # Validate college name
        if not college_name or len(college_name) < 2:
            return jsonify({
                "status": "error",
                "message": "College name is required and must be at least 2 characters",
                "timestamp": datetime.now().isoformat()
            }), 400

        logger.info(f"🔍 Searching coordinates for: {college_name}")

        # Geocode college name to coordinates
        try:
            location = geocoder.geocode(college_name, timeout=10)

            if location is None:
                # Try with "College" or "University" appended
                if 'college' not in college_name.lower() and 'university' not in college_name.lower():
                    location = geocoder.geocode(f"{college_name} University", timeout=10)

            if location is None:
                return jsonify({
                    "status": "error",
                    "message": f"Could not find coordinates for '{college_name}'. Try a more specific name.",
                    "suggestion": "Use full college name (e.g., 'Indian Institute of Technology Delhi')",
                    "timestamp": datetime.now().isoformat()
                }), 404

            coords = [location.latitude, location.longitude]
            logger.info(f"✅ Found coordinates: {coords} for {college_name}")

        except (GeocoderTimedOut, GeocoderServiceError) as e:
            logger.error(f"❌ Geocoding error: {str(e)}")
            return jsonify({
                "status": "error",
                "message": "Geocoding service temporarily unavailable",
                "error_details": str(e),
                "timestamp": datetime.now().isoformat()
            }), 503

        # Run satellite audit
        logger.info(f"📡 Running satellite audit for {college_name}...")
        try:
            audit_result = get_campus_audit(coords)
        except Exception as e:
            logger.error(f"❌ Audit failed: {str(e)}")
            return jsonify({
                "status": "error",
                "message": "Satellite audit failed",
                "error_details": str(e),
                "college_name": college_name,
                "coordinates": coords,
                "timestamp": datetime.now().isoformat()
            }), 500

        # Check if audit had errors
        if "error" in audit_result:
            return jsonify({
                "status": "error",
                "college_name": college_name,
                "coordinates": coords,
                "audit_error": audit_result.get("error"),
                "message": "No satellite data available for this location",
                "timestamp": datetime.now().isoformat()
            }), 404

        # Prepare response
        response = {
            "status": "success",
            "college_name": college_name,
            "coordinates": {
                "latitude": coords[0],
                "longitude": coords[1]
            },
            "thermal_audit": audit_result,
            "timestamp": datetime.now().isoformat()
        }

        # Add cooling cost analysis if requested
        if include_cooling_cost:
            try:
                logger.info(f"💰 Calculating cooling costs...")

                # Use calculated heat score or provided delta_t
                if delta_t is None:
                    # Estimate ΔT from heat score
                    # Heat Score formula: (ΔT / 5.0) * 50
                    heat_score = audit_result.get('Temperature_Change', {}).get('Heat_Score', 0)
                    delta_t = (heat_score / 50.0) * 5.0

                if delta_t > 0:
                    cooling_result = calculate_cooling_cost(
                        delta_t=delta_t,
                        building_stories=8,
                        building_area_sqm=building_area_sqm,
                        electricity_rate_inr_per_kwh=7.5
                    )
                    response['cooling_cost_analysis'] = cooling_result
                    logger.info(f"✅ Cooling cost: ₹{cooling_result['Annual_Cost_Impact']['extra_electricity_cost_inr_year']:,.0f}/year")

            except Exception as e:
                logger.warning(f"⚠️  Cooling cost calculation skipped: {str(e)}")
                response['cooling_cost_error'] = str(e)

        logger.info(f"✅ Audit complete for {college_name}")
        return jsonify(response), 200

    except Exception as e:
        logger.error(f"❌ Unexpected error: {str(e)}")
        return jsonify({
            "status": "error",
            "message": "Internal server error",
            "error_details": str(e),
            "timestamp": datetime.now().isoformat()
        }), 500


@app.route('/colleges', methods=['GET'])
def get_sample_colleges():
    """
    Returns list of sample colleges that can be audited.
    Useful for testing the API.
    """
    sample_colleges = [
        {
            "name": "IIT Delhi",
            "country": "India",
            "region": "Delhi"
        },
        {
            "name": "MIT",
            "country": "USA",
            "region": "Massachusetts"
        },
        {
            "name": "Harvard University",
            "country": "USA",
            "region": "Massachusetts"
        },
        {
            "name": "University of Tokyo",
            "country": "Japan",
            "region": "Tokyo"
        },
        {
            "name": "Delhi University",
            "country": "India",
            "region": "Delhi"
        },
        {
            "name": "IIT Bombay",
            "country": "India",
            "region": "Mumbai"
        },
        {
            "name": "Stanford University",
            "country": "USA",
            "region": "California"
        },
        {
            "name": "University of Delhi",
            "country": "India",
            "region": "Delhi"
        }
    ]
    return jsonify({
        "status": "success",
        "total_samples": len(sample_colleges),
        "samples": sample_colleges,
        "message": "Use any of these college names in /audit endpoint"
    }), 200


@app.route('/api/docs', methods=['GET'])
def api_docs():
    """API documentation endpoint"""
    docs = {
        "service": "Campus Thermal Audit API",
        "version": "1.0",
        "description": "Analyzes thermal characteristics of college campuses using Landsat satellite data",
        "endpoints": [
            {
                "path": "/health",
                "method": "GET",
                "description": "Health check endpoint"
            },
            {
                "path": "/audit",
                "method": "POST/GET",
                "description": "Run thermal audit for a college",
                "parameters": {
                    "college_name": {
                        "type": "string",
                        "required": True,
                        "description": "Name of the college (e.g., 'IIT Delhi', 'MIT', 'Harvard University')"
                    },
                    "include_cooling_cost": {
                        "type": "boolean",
                        "required": False,
                        "default": True,
                        "description": "Include cooling cost analysis"
                    },
                    "delta_t": {
                        "type": "float",
                        "required": False,
                        "description": "Temperature difference in °C (optional, auto-calculated if not provided)"
                    },
                    "building_area_sqm": {
                        "type": "float",
                        "required": False,
                        "default": 5000,
                        "description": "Building floor area in square meters"
                    }
                },
                "examples": {
                    "POST": {
                        "url": "http://localhost:5000/audit",
                        "body": {
                            "college_name": "IIT Delhi",
                            "include_cooling_cost": True
                        }
                    },
                    "GET": "http://localhost:5000/audit?college_name=MIT&include_cooling_cost=true"
                }
            },
            {
                "path": "/colleges",
                "method": "GET",
                "description": "Get list of sample colleges for testing"
            },
            {
                "path": "/api/docs",
                "method": "GET",
                "description": "API documentation"
            }
        ],
        "response_format": {
            "status": "success|error",
            "college_name": "string",
            "coordinates": {"latitude": float, "longitude": float},
            "thermal_audit": {
                "Temperature_Change": {"Heat_Score": float},
                "Vegetation_Change": {"Tree_Loss_Percentage": float},
                "Energy_Impact": {"Energy_Loss_Estimate_Percent": float}
            },
            "cooling_cost_analysis": {
                "Annual_Cost_Impact": {"extra_electricity_cost_inr_year": float}
            }
        }
    }
    return jsonify(docs), 200


@app.errorhandler(404)
def not_found(error):
    """Handle 404 errors"""
    return jsonify({
        "status": "error",
        "message": "Endpoint not found",
        "available_endpoints": ["/audit", "/colleges", "/health", "/api/docs"],
        "timestamp": datetime.now().isoformat()
    }), 404


@app.errorhandler(500)
def internal_error(error):
    """Handle 500 errors"""
    return jsonify({
        "status": "error",
        "message": "Internal server error",
        "timestamp": datetime.now().isoformat()
    }), 500


if __name__ == '__main__':
    print("\n" + "="*80)
    print("🌍 Campus Thermal Audit API")
    print("="*80)
    print("📡 Starting Flask API server...")
    print("🌐 API Documentation: http://localhost:5000/api/docs")
    print("📋 Sample Colleges: http://localhost:5000/colleges")
    print("✅ Health Check: http://localhost:5000/health")
    print("\n💡 Example audit (POST):")
    print('   curl -X POST http://localhost:5000/audit \\')
    print('   -H "Content-Type: application/json" \\')
    print('   -d \'{"college_name": "IIT Delhi"}\'')
    print("\n💡 Example audit (GET):")
    print('   http://localhost:5000/audit?college_name=MIT')
    print("="*80 + "\n")

    # Start server
    app.run(
        host='0.0.0.0',
        port=5000,
        debug=True,
        threaded=True
    )

"""Central configuration and HARD safety limits for the SpaceMolt MAS.

The limits below are enforced in code (game.py / roles.py), not by prompting an LLM.
"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOGS = Path(os.environ['MAS_LOGS']) if os.environ.get('MAS_LOGS') else ROOT / 'logs'
DB_PATH = str(LOGS / 'mas.sqlite3')

MCP_URL = 'https://game.spacemolt.com/mcp/v2'
VAULT = 'spacemolt-course-test'          # Windows Credential Manager service name (same as starter)
MODEL = 'openai/gpt-oss-20b'

PILOTS = {'mining': 'AI26-G24-A', 'trading': 'AI26-G24-B'}
PORTS = {'mining': 9999, 'trading': 9998}

# World facts learned from the read-only probe (Haven, Nebula capital)
HOME_BASE = 'grand_exchange_station'
HOME_POI = 'grand_exchange'
HOME_SYSTEM = 'haven'
BELT_POI = 'commerce_fields'

# ---- hard safety limits -------------------------------------------------
MAX_SPEND_PER_PILOT = 800          # credits a pilot may spend on purchases in total
MAX_TRADE_UNITS = 12               # never buy/sell more than this per order
MAX_TRADE_COST = 220               # max estimated cost of one purchase
MAX_MINE_CYCLES = 400              # hard stop for one mining task
MAX_MINING_DIFFICULTY = 3
ALLOWED_TRADING_MISSIONS = ('market_participation_buying', 'market_participation_selling')

# Actions an agent may ever send to the game (everything else is refused locally).
QUERY_ACTIONS = {
    'spacemolt': {'get_status', 'get_player', 'get_location', 'get_ship', 'get_cargo', 'get_system',
                  'get_poi', 'get_nearby', 'get_missions', 'get_active_missions', 'completed_missions',
                  'get_queue', 'get_skills', 'get_notifications', 'find_route', 'inspect', 'get_base'},
    'spacemolt_market': {'view_market', 'estimate_purchase', 'analyze_market'},
}
MUTATION_ACTIONS = {
    'spacemolt': {'mine', 'travel', 'dock', 'undock', 'accept_mission', 'complete_mission', 'buy', 'sell', 'jettison'},
}
# No jump (distance budget), no combat, jettison only of unneeded ore at the belt, no scrap, no smuggling, no external transfers.

MISSION_TITLES = {'market_participation_buying': 'Market Participation: Buying',
                  'market_participation_selling': 'Market Participation: Selling'}

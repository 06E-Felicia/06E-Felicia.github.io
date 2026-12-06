"""Build exact subway ticket sections once for use at both zoom levels."""

from build_jprail_pass_ranges import DATA, build
import json


if __name__ == '__main__':
    products = json.loads((DATA / 'subway-passes.json').read_text())['passes']
    partials = [
        {
            'id': product['id'],
            'railOverrides': product['sections'],
            'throughStops': product.get('throughStops', []),
            'stationPins': {'source': product.get('scopeSource', product['source'])},
        }
        for product in products if product.get('sections')
    ]
    build(output_path=DATA / 'subway-pass-ranges.json', passes=partials)

"""Simulate the device-control protocol for local UI acceptance, never physical validation.

Staff must enroll the id first. DEVICE_CONTROL_TOKEN is that test device's token.
Only stdlib. No telemetry, Wi-Fi access, or UART. Do not run against production.
"""
import argparse
import json
import os
import time
import urllib.request
import uuid


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', default='http://127.0.0.1:8081')
    parser.add_argument('--device', default='esp32-020000000104')
    args = parser.parse_args()
    if not args.url.startswith(('http://127.0.0.1:', 'http://localhost:')):
        parser.error('This acceptance simulator is restricted to localhost.')
    token = os.environ.get('DEVICE_CONTROL_TOKEN', '')
    if not token:
        parser.error('Set DEVICE_CONTROL_TOKEN for an enrolled test device.')
    boot, result, last = str(uuid.uuid4()), None, None
    ready_at = 0.0
    ssid = 'Entreprise'
    networks = [
        {'ssid':'Entreprise', 'rssi':-42, 'security':'personal'},
        {'ssid':'Entreprise-Invités', 'rssi':-58, 'security':'personal'},
        {'ssid':'Salle de réunion', 'rssi':-72, 'security':'personal'},
        {'ssid':'eduroam', 'rssi':-64, 'security':'enterprise'},
    ]
    snapshot = {'radar_id': 1, 'revision': 1, 'gate_cm': 75, 'config': {
        'moving_max_gate': 4, 'stationary_max_gate': 5, 'disappearance_s': 5,
        'moving_thresholds': [50]*9, 'stationary_thresholds': [0, 0]+[40]*7}}
    while True:
        body = {'device_id': args.device, 'boot_id': boot, 'wifi_ssid': ssid, 'wifi_rssi': -55,
                'radar_ids': [1], 'result': result if time.monotonic() >= ready_at else None}
        request = urllib.request.Request(args.url+'/api/v1/device-control/poll', method='POST',
            data=json.dumps(body).encode(), headers={'Content-Type':'application/json','X-Device-Token':token,'X-Device-Audio':'1'})
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                command = json.load(response)['command']
            if command is None:
                result = None
            elif command['id'] != last:
                last = command['id']; p = command['payload']
                ready_at = time.monotonic() + {'identify': 3.2, 'test_detection': 30}.get(command['kind'], 0)
                result = {'command_id': last, 'ok': True}
                if command['kind'] == 'scan_wifi':
                    result['networks'] = networks
                elif command['kind'] == 'set_wifi':
                    ssid = p['ssid']
                elif command['kind'] in ('read_radar','set_range'):
                    if command['kind'] == 'set_range':
                        if p['expected_revision'] != snapshot['revision'] or p['expected_gate_cm'] != snapshot['gate_cm']:
                            result = {'command_id':last,'ok':False,'error_code':'CONFIGURATION_MODIFIEE_RELIRE'}
                        else:
                            snapshot['config'].update({k:p[k] for k in ('moving_max_gate','stationary_max_gate')})
                            snapshot['revision'] += 1
                    if result['ok']:
                        result['snapshot'] = snapshot
                print('SIMULATION :', command['kind'], 'traitée ; aucune opération matérielle.', flush=True)
        except (OSError, ValueError, KeyError) as error:
            print('SIMULATION : serveur indisponible', type(error).__name__, flush=True)
        time.sleep(2)


if __name__ == '__main__':
    main()

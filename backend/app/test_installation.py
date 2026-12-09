"""Real HTTP/DB lifecycle: tenant access, leases, replay, confirmation, and secret handling."""
from datetime import timedelta
import json
from uuid import UUID

from cryptography.fernet import Fernet
import pytest
from sqlalchemy import select

from app import clock
from app.models import Device, Space
from app.models.device_installation import DeviceCommand, DeviceInstallation
from app.services.installation import invalidate

ID = "esp32-0123456789AB"
BASE = f"/api/v1/installations/{ID}"


@pytest.fixture
def rig(client, claims):
    claims['groups'] = ['project-members']
    r = client.post('/api/v1/staff/device-installations', json={'device_id': ID, 'organization': 'demo-a'})
    assert r.status_code == 200
    token = r.json()['control_token']
    claims['groups'] = ['facility-managers']
    def poll(result=None, boot='boot-a', ssid='Office', audio=False, radars=(1,), radar_count=None):
        headers = {'X-Device-Token': token}
        if audio:
            headers['X-Device-Audio'] = '1'
        if radar_count is not None:
            headers['X-Device-Radar-Count'] = str(radar_count)
        return client.post('/api/v1/device-control/poll', headers=headers, json={
            'device_id': ID, 'boot_id': boot, 'wifi_ssid': ssid, 'wifi_rssi': -55,
            'radar_ids': list(radars), 'result': result})
    return poll, token


def snapshot(moving=4, static=5):
    return {'radar_id': 1, 'revision': 123, 'gate_cm': 75, 'config': {
        'moving_max_gate': moving, 'stationary_max_gate': static, 'disappearance_s': 5,
        'moving_thresholds': [50]*9, 'stationary_thresholds': [0, 0]+[40]*7}}


def read(client, poll):
    assert poll().status_code == 200
    command = client.post(BASE+'/commands', json={'kind': 'read_radar'}).json()
    assert poll().json()['command']['id'] == command['id']
    result = {'command_id': command['id'], 'ok': True, 'snapshot': snapshot()}
    assert poll(result).json()['command'] is None
    return command


def test_fm_employee_staff_and_other_company(client, claims, rig):
    poll, token = rig
    assert client.get(BASE).status_code == 200
    claims['groups'] = []
    assert client.get(BASE).status_code == 403
    assert client.post(BASE+'/commands', json={'kind': 'read_radar'}).status_code == 403
    claims['groups'] = ['facility-managers']; claims['organization'] = ['demo-b']
    assert client.get(BASE).status_code == 404
    assert client.get('/api/v1/installations').json() == []
    assert client.post(BASE+'/space', json={'name':'Other', 'type':'meeting_room', 'capacity':4}).status_code == 404
    claims['groups'] = ['project-members']
    assert client.get(BASE).status_code == 403


def test_poll_requires_own_token_not_shared_telemetry_key(client, rig, settings_env):
    poll, token = rig
    settings_env(DEVICE_API_KEY='shared-key')
    body = {'device_id':ID, 'boot_id':'boot', 'wifi_ssid':'Office', 'wifi_rssi':-50, 'radar_ids':[1]}
    for given in ['', 'shared-key']:
        assert client.post('/api/v1/device-control/poll', headers={'X-Device-Token':given}, json=body).status_code == 401
    body['device_id'] = 'esp32-FFFFFFFFFFFF'
    assert client.post('/api/v1/device-control/poll', headers={'X-Device-Token':token}, json=body).status_code == 401
    assert poll().status_code == 200


def test_read_write_replay_and_confirmation(client, rig):
    poll, token = rig
    read(client, poll)
    cmd = client.post(BASE+'/commands', json={'kind':'set_range', 'radar_id':1, 'moving_max_gate':6,
        'stationary_max_gate':5, 'expected_revision':123, 'expected_gate_cm':75}).json()
    dispatch = poll().json()['command']
    assert dispatch['id'] == cmd['id'] and dispatch['kind'] == 'set_range'
    assert poll().json()['command']['id'] == cmd['id']  # same lease after a lost reply
    assert client.get(BASE).json()['command']['status'] == 'running'
    result = {'command_id':cmd['id'], 'ok':True, 'snapshot':snapshot(6)}
    assert poll(result).json()['command'] is None
    assert poll(result).json()['command'] is None  # duplicate completion is idempotent
    view = client.get(BASE).json()
    assert view['radar_configs']['1']['config']['moving_max_gate'] == 6
    assert view['command']['status'] == 'succeeded'
    assert 'payload' not in view['command'] and token not in json.dumps(view)
    assert client.get(BASE).headers['cache-control'] == 'no-store'


def test_changes_to_sensitivity_are_not_confirmed(client, rig):
    poll, _ = rig
    read(client, poll)
    cmd = client.post(BASE+'/commands', json={'kind':'set_range', 'moving_max_gate':6,
        'stationary_max_gate':5, 'expected_revision':123, 'expected_gate_cm':75}).json()
    poll()
    wrong = snapshot(6); wrong['config']['moving_thresholds'][4] = 77
    poll({'command_id':cmd['id'], 'ok':True, 'snapshot':wrong})
    assert client.get(BASE).json()['command']['error_code'] == 'RADAR_NOT_CONFIRMED'


def test_two_radars_keep_independent_ranges_and_detection_tests(client, rig):
    poll, _ = rig
    def online(result=None):
        response = poll(result, radars=(1, 2), audio=True, radar_count=2)
        assert response.status_code == 200
        return response.json()['command']

    def dispatch(kind, radar_id, **params):
        response = client.post(BASE+'/commands', json={'kind': kind, 'radar_id': radar_id, **params})
        assert response.status_code == 201 and response.json()['radar_id'] == radar_id
        command = online()
        assert command['id'] == response.json()['id'] and command['payload']['radar_id'] == radar_id
        return command['id']

    assert poll().status_code == 200 and client.get(BASE).json()['radar_count'] is None
    assert poll(radars=(1,), radar_count=2).status_code == 200
    view = client.get(BASE).json()
    assert view['radar_count'] == 2 and view['radar_ids'] == [1]
    assert client.post(BASE+'/commands', json={'kind': 'read_radar', 'radar_id': 2}).json()['detail'] == 'RADAR_UNAVAILABLE'
    online()
    radar1 = snapshot(2, 2)
    radar2 = snapshot(7, 7) | {'radar_id': 2, 'revision': 456, 'gate_cm': 20}
    for measurement in (radar1, radar2):
        cmd = dispatch('read_radar', measurement['radar_id'])
        online({'command_id': cmd, 'ok': True, 'snapshot': measurement})

    write = {'moving_max_gate': 3, 'stationary_max_gate': 3,
             'expected_revision': radar2['revision'], 'expected_gate_cm': radar2['gate_cm']}
    wrong_port = client.post(BASE+'/commands', json={'kind': 'set_range', 'radar_id': 1, **write})
    assert wrong_port.json()['detail'] == 'RADAR_CONFIG_CHANGED'
    cmd = dispatch('set_range', 2, **write)
    online({'command_id': cmd, 'ok': True, 'snapshot': radar1})
    view = client.get(BASE).json()
    assert view['radar_configs'] == {'1': radar1, '2': radar2} and view['radar_read_required'] == [2]
    assert view['command']['radar_id'] == 2 and view['command']['error_code'] == 'RADAR_NOT_CONFIRMED'
    cmd = dispatch('read_radar', 2)
    online({'command_id': cmd, 'ok': True, 'snapshot': radar2})
    cmd = dispatch('set_range', 2, **write)
    updated = radar2 | {'revision': 789, 'config': {**radar2['config'], 'moving_max_gate': 3, 'stationary_max_gate': 3}}
    online({'command_id': cmd, 'ok': True, 'snapshot': updated})
    assert client.get(BASE).json()['radar_configs'] == {'1': radar1, '2': updated}
    for radar_id in (2, 1):
        cmd = dispatch('test_detection', radar_id)
        online({'command_id': cmd, 'ok': True})
        feedback = client.get(BASE).json()['command']
        assert feedback['radar_id'] == radar_id and feedback['status'] == 'succeeded'


def test_expiry_restart_and_command_exclusion(client, rig, frozen_clock):
    poll, _ = rig
    poll()
    assert client.post(BASE+'/commands', json={'kind':'read_radar'}).status_code == 201
    assert client.post(BASE+'/commands', json={'kind':'read_radar'}).status_code == 409
    poll()
    poll(boot='boot-b')
    assert client.get(BASE).json()['command']['error_code'] == 'DEVICE_RESTARTED'
    assert client.post(BASE+'/commands', json={'kind':'read_radar'}).status_code == 201
    frozen_clock.now += timedelta(seconds=121)
    assert client.get(BASE).json()['command']['status'] == 'expired'
    assert not client.get(BASE).json()['online']


def test_initial_offline_read_required_and_bad_input(client, rig, db, frozen_clock):
    poll, _ = rig
    assert db.get(Device, ID).last_seen_at <= frozen_clock.now - timedelta(seconds=30)
    assert client.post(BASE+'/commands', json={'kind':'read_radar'}).json()['detail'] == 'DEVICE_OFFLINE'
    poll()
    assert client.post(BASE+'/commands', json={'kind':'set_range'}).json()['detail'] == 'RADAR_READ_REQUIRED'
    assert client.post(BASE+'/commands', json={'kind':'read_radar', 'radar_id':2}).json()['detail'] == 'RADAR_UNAVAILABLE'
    assert client.post(BASE+'/commands', json={'kind':'set_range', 'moving_max_gate':9}).status_code == 422


def test_wifi_encryption_erasure_no_password_in_responses(client, db, rig, settings_env):
    poll, _ = rig
    poll(); settings_env(DEVICE_COMMAND_KEY=Fernet.generate_key().decode())
    cmd = client.post(BASE+'/commands', json={'kind':'set_wifi', 'ssid':'NewOffice', 'password':'a-private-password'}).json()
    row = db.scalar(select(DeviceCommand))
    assert 'a-private-password' not in json.dumps(row.payload)
    assert 'a-private-password' not in row.secret_payload
    assert 'password' not in json.dumps(client.get(BASE).json())
    payload = poll().json()['command']['payload']
    assert payload['password'] == 'a-private-password'
    poll({'command_id':cmd['id'], 'ok':True}, ssid='NewOffice')
    db.expire_all(); assert row.secret_payload is None
    assert client.get(BASE).json()['command']['status'] == 'succeeded'
    bad = client.post(BASE+'/commands', json={'kind':'set_wifi', 'ssid':'New', 'password':'bad'})
    assert bad.status_code == 422 and 'bad' not in bad.text
    for password in ['private\n123', 'privateé123']:
        invalid = client.post(BASE+'/commands', json={'kind':'set_wifi','ssid':'New','password':password})
        assert invalid.status_code == 422 and password not in invalid.text


def test_failed_radar_still_requires_read_after_a_wifi_command(client, rig, settings_env):
    poll, _ = rig
    read(client, poll)
    cmd = client.post(BASE+'/commands', json={'kind':'read_radar'}).json()
    poll(); poll({'command_id':cmd['id'], 'ok':False, 'error_code':'TIMEOUT_ACK'})
    settings_env(DEVICE_COMMAND_KEY=Fernet.generate_key().decode())
    wifi = client.post(BASE+'/commands', json={'kind':'set_wifi','ssid':'New','password':'private123'}).json()
    poll(); poll({'command_id':wifi['id'],'ok':True},ssid='New')
    assert client.get(BASE).json()['radar_read_required'] == [1]
    assert client.post(BASE+'/commands', json={'kind':'set_range','moving_max_gate':6,
        'stationary_max_gate':5,'expected_revision':123,'expected_gate_cm':75}).json()['detail'] == 'RADAR_READ_REQUIRED'
    read(client, poll)
    assert client.get(BASE).json()['radar_read_required'] == []


def test_wifi_expiry_erases_encrypted_secret_and_rejects_late_success(client, db, rig, settings_env, frozen_clock):
    poll, _ = rig
    poll(); settings_env(DEVICE_COMMAND_KEY=Fernet.generate_key().decode())
    cmd = client.post(BASE+'/commands', json={'kind':'set_wifi','ssid':'New','password':'private123'}).json()
    poll()
    frozen_clock.now += timedelta(seconds=121)
    poll({'command_id':cmd['id'],'ok':True},ssid='New')
    assert client.get(BASE).json()['command']['status'] == 'expired'
    assert db.scalar(select(DeviceCommand)).secret_payload is None


def test_wifi_requires_key_and_real_network_confirmation(client, rig, settings_env):
    poll, _ = rig
    poll(); settings_env(DEVICE_COMMAND_KEY='')
    assert client.post(BASE+'/commands', json={'kind':'set_wifi','ssid':'New','password':'private123'}).status_code == 503
    settings_env(DEVICE_COMMAND_KEY=Fernet.generate_key().decode())
    cmd = client.post(BASE+'/commands', json={'kind':'set_wifi','ssid':'New','password':'private123'}).json()
    poll(); poll({'command_id':cmd['id'],'ok':True},ssid='Old')
    assert client.get(BASE).json()['command']['error_code'] == 'WIFI_NOT_CONFIRMED'


def test_atomic_space_creation_stays_sealed_and_keeps_all_fields(client, db, rig):
    body = {'name':'Atlas','type':'meeting_room','description':'Une salle lumineuse','capacity':8,'floor':2,
            'equipment':['Écran','Tableau blanc'],'min_duration_min':35,'max_duration_min':120,'is_active':False}
    r = client.post(BASE+'/space', json=body)
    assert r.status_code == 201
    for k, v in body.items(): assert r.json()[k] == v
    assert client.get(BASE).json()['seal'] == 'sealed'
    assert client.get(BASE).json()['space_id'] == r.json()['id']
    assert client.post(BASE+'/space', json=body).status_code == 409
    assert len(db.scalars(select(Space)).all()) == 1


def test_revoking_or_reassigning_prevents_device_poll(client, db, rig, claims):
    poll, _ = rig
    poll(); client.post(BASE+'/commands', json={'kind':'read_radar'})
    invalidate(db, ID); db.commit()
    assert poll().status_code == 401
    assert client.get(BASE).json()['command']['error_code'] == 'DEVICE_REASSIGNED'
    assert not client.get(BASE).json()['control_ready']


def test_enrollment_is_staff_only_and_tokens_rotated(client, claims, rig):
    poll, _ = rig
    assert client.post('/api/v1/staff/device-installations', json={'device_id':ID,'organization':'demo-a'}).status_code == 403
    claims['groups'] = ['project-members']
    assert client.post('/api/v1/staff/device-installations', json={'device_id':ID,'organization':'demo-a'}).status_code == 200
    assert poll().status_code == 401


def test_wifi_scan_is_device_reported_sorted_deduplicated_and_tenant_scoped(client, rig, claims):
    poll, _ = rig
    poll()
    cmd = client.post(BASE+'/commands', json={'kind':'scan_wifi'}).json()
    assert poll().json()['command']['payload'] == {}
    networks = [{'ssid':'Office','rssi':-80,'security':'personal'},
                {'ssid':'Guests','rssi':-60,'security':'personal'},
                {'ssid':'Office','rssi':-42,'security':'personal'},
                {'ssid':'eduroam','rssi':-65,'security':'enterprise'}]
    assert client.get(BASE).json()['wifi_networks'] == []
    poll({'command_id':cmd['id'],'ok':True,'networks':networks})
    view = client.get(BASE).json()
    assert [n['ssid'] for n in view['wifi_networks']] == ['Office','Guests','eduroam']
    assert view['wifi_networks'][0]['rssi'] == -42 and view['wifi_scanned_at'] is not None
    assert view['command']['status'] == 'succeeded' and view['radar_read_required'] == []
    claims['organization'] = ['demo-b']
    assert client.get(BASE).status_code == 404


def test_wifi_scan_empty_failure_and_reboot_do_not_invent_networks(client, rig):
    poll, _ = rig
    poll()
    for result, status in [({'ok':True},'failed'), ({'ok':True,'networks':[]},'succeeded'),
                           ({'ok':False,'error_code':'WIFI_SCAN_FAILED'},'failed')]:
        cmd = client.post(BASE+'/commands', json={'kind':'scan_wifi'}).json()
        poll(); poll({'command_id':cmd['id'], **result})
        assert client.get(BASE).json()['command']['status'] == status
    cmd = client.post(BASE+'/commands', json={'kind':'scan_wifi'}).json()
    poll(); poll({'command_id':cmd['id'],'ok':True,'networks':[{'ssid':'Office','rssi':-50,'security':'personal'}]})
    poll(boot='restarted')
    assert client.get(BASE).json()['wifi_networks'] == []
    assert client.get(BASE).json()['wifi_scanned_at'] is None


def test_bad_scan_does_not_invalidate_radar_and_rejects_unbounded_results(client, rig):
    poll, _ = rig
    read(client, poll)
    cmd = client.post(BASE+'/commands', json={'kind':'scan_wifi'}).json()
    poll()
    invalid = {'command_id':cmd['id'],'ok':True,'networks':[{'ssid':'x'*33,'rssi':-50,'security':'personal'}]}
    assert poll(invalid).status_code == 422
    invalid['networks'] = [{'ssid':'Office','rssi':-50,'security':'personal'}]*13
    assert poll(invalid).status_code == 422
    poll({'command_id':cmd['id'],'ok':False,'error_code':'WIFI_SCAN_FAILED'})
    assert client.post(BASE+'/commands', json={'kind':'set_range','moving_max_gate':6,
        'stationary_max_gate':5,'expected_revision':123,'expected_gate_cm':75}).status_code == 201


def _space(client, name='Atlas'):
    return client.post('/api/v1/spaces', json={'name': name, 'type': 'meeting_room', 'capacity': 6}).json()


def test_attach_to_existing_space_keeps_token_and_seal(client, db, rig):
    poll, _ = rig
    space = _space(client)
    r = client.post(BASE + '/attach', json={'space_id': space['id']})
    assert r.status_code == 200 and r.json()['id'] == space['id']
    assert client.get(BASE).json()['space_id'] == space['id']
    assert client.get(BASE).json()['seal'] == 'sealed'
    assert poll().status_code == 200  # token not revoked
    assert client.post(BASE + '/attach', json={'space_id': space['id']}).json()['detail'] == 'DEVICE_ALREADY_ASSIGNED'


def test_attach_refuses_space_with_box_other_company_and_roles(client, db, claims, rig):
    space = _space(client)
    db.add(Device(id='esp32-00000000000B', space_id=UUID(space['id'])))
    db.commit()
    r = client.post(BASE + '/attach', json={'space_id': space['id']})
    assert (r.status_code, r.json()['detail']) == (409, 'SPACE_HAS_DEVICE')
    claims['organization'] = ['demo-b']
    other = _space(client, 'Other')
    claims['organization'] = ['demo-a']
    r = client.post(BASE + '/attach', json={'space_id': other['id']})
    assert (r.status_code, r.json()['detail']) == (404, 'SPACE_NOT_FOUND')
    claims['organization'] = ['demo-b']
    r = client.post(BASE + '/attach', json={'space_id': other['id']})
    assert (r.status_code, r.json()['detail']) == (404, 'DEVICE_NOT_FOUND')
    claims['organization'] = ['demo-a']
    for groups in ([], ['project-members']):
        claims['groups'] = groups
        assert client.post(BASE + '/attach', json={'space_id': space['id']}).status_code == 403


def test_attach_race_on_unique_space_is_409(client, db, rig, monkeypatch):
    space = _space(client)
    db.add(Device(id='esp32-00000000000B', space_id=UUID(space['id'])))
    db.commit()
    # The pre-check misses a concurrent attach: the unique constraint must still answer 409, not 500.
    monkeypatch.setattr('app.services.installation._space_has_device', lambda db, space_id: False)
    r = client.post(BASE + '/attach', json={'space_id': space['id']})
    assert (r.status_code, r.json()['detail']) == (409, 'SPACE_HAS_DEVICE')


def test_installation_reports_telemetry_status_and_new_link(client, claims, db, rig):
    assert client.get(BASE).json()['telemetry_online'] is False  # enroll backdates last_seen_at by 30 s
    db.get(Device, ID).last_seen_at = clock.now()
    db.commit()
    assert client.get(BASE).json()['telemetry_online'] is True
    claims['groups'] = ['project-members']
    r = client.post('/api/v1/staff/device-installations', json={'device_id': ID, 'organization': 'demo-a'})
    assert r.json()['installation_path'] == f'/admin/spaces?device={ID}'


def test_fm_detach_and_move_keep_the_token(client, claims, rig):
    poll, _ = rig
    space, other = _space(client), _space(client, 'Other')
    assert client.post(BASE + '/attach', json={'space_id': space['id']}).status_code == 200
    assert client.patch(f'/api/v1/devices/{ID}', json={'space_id': other['id']}).status_code == 200
    assert client.patch(f'/api/v1/devices/{ID}', json={'space_id': None}).status_code == 200
    assert client.get(BASE).json()['control_ready'] is True
    assert poll().status_code == 200
    assert client.post(BASE + '/attach', json={'space_id': space['id']}).status_code == 200  # attachable again


def test_enrolling_for_another_company_detaches_and_revokes(client, claims, db, rig):
    poll, _ = rig
    space = _space(client)
    assert client.post(BASE + '/attach', json={'space_id': space['id']}).status_code == 200
    claims['groups'] = ['project-members']
    r = client.post('/api/v1/staff/device-installations', json={'device_id': ID, 'organization': 'demo-b'})
    assert r.status_code == 200
    assert poll().status_code == 401  # old token revoked
    db.expire_all()
    assert db.get(Device, ID).space_id is None
    claims['groups'] = ['facility-managers']
    assert client.get(BASE).status_code == 404  # no longer demo-a's

def test_audio_commands_use_advertised_hardware_and_preserve_range(client, rig):
    poll, _ = rig
    read(client, poll)
    before = client.get(BASE).json()['radar_configs']
    def send(kind):
        return client.post(BASE+'/commands', json={'kind': kind, 'radar_id': 1})
    assert send('identify').json()['detail'] == 'AUDIO_UNAVAILABLE'
    assert poll(audio=True, radars=()).is_success
    assert client.get(BASE).json()['audio_available']
    assert send('test_detection').json()['detail'] == 'RADAR_UNAVAILABLE'
    for kind in ('identify', 'test_detection'):
        cmd = send(kind).json()
        assert send(kind).status_code == 409
        delivery = poll(audio=True).json()['command']
        assert delivery['kind'] == kind and delivery['id'] == cmd['id']
        assert delivery['payload'] == ({} if kind == 'identify' else {'radar_id': 1})
        assert poll(audio=True).json()['command']['id'] == cmd['id']
        assert poll({'command_id':cmd['id'], 'ok':True}, audio=True).json()['command'] is None
        view = client.get(BASE).json()
        assert view['command']['status'] == 'succeeded'
        assert view['radar_configs'] == before and view['radar_read_required'] == []
    poll(boot='previous-firmware')
    assert not client.get(BASE).json()['audio_available']
    assert send('test_detection').json()['detail'] == 'AUDIO_UNAVAILABLE'

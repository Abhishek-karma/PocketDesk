import 'package:flutter_test/flutter_test.dart';
import 'package:pocketdesk/core/models.dart';

void main() {
  const fingerprint =
      'a56d0e9ff02cdc5b504a18732d84b5fd74debe32845b6314cf480b76cfa1fa0a';

  test('parses the pairing QR payload', () {
    final payload = QrPayload.parse(
      'https://192.168.1.5:8765/?code=123456&fp=$fingerprint',
    );
    expect(payload, isNotNull);
    expect(payload!.endpoint.host, '192.168.1.5');
    expect(payload.endpoint.port, 8765);
    expect(payload.endpoint.fingerprint, fingerprint);
    expect(payload.code, '123456');
  });

  test('rejects malformed pairing payloads', () {
    expect(QrPayload.parse('http://192.168.1.5:8765/?code=123456&fp=$fingerprint'),
        isNull);
    expect(QrPayload.parse('https://192.168.1.5:8765/?code=12345&fp=$fingerprint'),
        isNull);
    expect(QrPayload.parse('https://192.168.1.5:8765/?code=123456&fp=abc'),
        isNull);
    expect(QrPayload.parse('https://192.168.1.5:8765/?fp=$fingerprint'), isNull);
  });

  test('serializes and restores credentials', () {
    const credentials = DeviceCredentials(
      host: '192.168.1.5',
      port: 8765,
      fingerprint: fingerprint,
      token: 'secret-token',
      deviceName: 'Pixel 8',
      serverName: 'MY-PC',
    );
    final restored = DeviceCredentials.fromJsonString(
      '{"host":"192.168.1.5","port":8765,"fingerprint":"$fingerprint",'
      '"token":"secret-token","device":"Pixel 8","server":"MY-PC"}',
    );
    expect(restored?.token, credentials.token);
    expect(restored?.endpoint.port, 8765);
    expect(DeviceCredentials.fromJsonString('{"host":1}'), isNull);
    expect(DeviceCredentials.fromJsonString('not json'), isNull);
  });
}

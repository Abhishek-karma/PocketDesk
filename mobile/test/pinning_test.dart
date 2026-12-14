import 'dart:convert';
import 'dart:typed_data';

import 'package:crypto/crypto.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:pocketdesk/core/pinning.dart';

void main() {
  test('accepts the pinned certificate and rejects any other (M6 test 14)', () {
    final certificateDer = Uint8List.fromList(
      List<int>.generate(64, (index) => index),
    );
    final fingerprint = sha256.convert(certificateDer).toString();

    expect(CertificatePin.matches(certificateDer, fingerprint), isTrue);
    expect(
      CertificatePin.matches(
        certificateDer,
        '0' * 64,
      ),
      isFalse,
    );
    expect(CertificatePin.matches(certificateDer, 'not-a-fingerprint'), isFalse);
  });

  test('fingerprint is lowercase hex of the DER bytes', () {
    final der = Uint8List.fromList(utf8.encode('pocketdesk'));
    final expected = sha256.convert(der).toString().toLowerCase();
    expect(CertificatePin.fingerprint(der), expected);
    expect(CertificatePin.fingerprint(der), hasLength(64));
  });
}

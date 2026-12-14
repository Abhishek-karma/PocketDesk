import 'dart:io';

import 'package:crypto/crypto.dart';

/// Strict certificate pinning: the DER certificate must hash to the QR value.
class CertificatePin {
  static String fingerprint(List<int> der) =>
      sha256.convert(der).toString().toLowerCase();

  static bool matches(List<int> der, String expected) {
    final normalized = expected.trim().toLowerCase();
    if (!RegExp(r'^[0-9a-f]{64}$').hasMatch(normalized)) return false;
    return fingerprint(der) == normalized;
  }
}

HttpClient pinnedHttpClient(String expectedFingerprint) {
  final context = SecurityContext(withTrustedRoots: false);
  final client = HttpClient(context: context);
  client.badCertificateCallback = (certificate, host, port) =>
      CertificatePin.matches(certificate.der, expectedFingerprint);
  return client;
}

/// Plain-language connection and feature errors with a clear next action.
class FriendlyError {
  const FriendlyError(this.message, {this.actionLabel});

  final String message;
  final String? actionLabel;
}

FriendlyError friendlyErrorFor(String raw, {String code = ''}) {
  final lowerCode = code.trim().toLowerCase();
  final lower = raw.trim().toLowerCase();

  if (lowerCode == 'tls' ||
      lower.contains('certificate fingerprint') ||
      lower.contains('certificate') ||
      lower.contains('handshake')) {
    return const FriendlyError(
      "This PC's security certificate changed. Pair again by scanning the QR code on your PC.",
      actionLabel: 'Pair again',
    );
  }
  if (lowerCode == 'identity' || lower.contains('identity key changed')) {
    return const FriendlyError(
      "This PC's identity doesn't match your saved pairing. Pair again only if you reinstalled PocketDesk on the PC.",
      actionLabel: 'Pair again',
    );
  }
  if (lowerCode == 'pairing_denied' ||
      lower.contains('pairing denied')) {
    return const FriendlyError(
      'Pairing was denied on your PC. Tap Allow on the PC when the request appears, then try again.',
      actionLabel: 'Try again',
    );
  }
  if (lowerCode == 'clock_skew' || lower.contains('clock skew')) {
    return const FriendlyError(
      "Your phone's clock is out of sync with your PC. Turn on automatic date and time on your phone, then try again.",
      actionLabel: 'Retry',
    );
  }
  if (lowerCode == 'auth_failed' ||
      lower.contains('revoked') ||
      lower.contains('invalid token') ||
      lower.contains('connection rejected')) {
    return const FriendlyError(
      'This phone is no longer paired with your PC. Scan the QR code on your PC to connect again.',
      actionLabel: 'Pair again',
    );
  }
  if (lower.contains('device key required')) {
    return const FriendlyError(
      'This PC requires key-based pairing for this phone. Pair again by scanning the QR code on your PC.',
      actionLabel: 'Pair again',
    );
  }
  if (lowerCode == 'unsupported' ||
      lower.contains('does not support v2') ||
      lower.contains('protocol version')) {
    return const FriendlyError(
      'This PC is running an older version of PocketDesk. Update PocketDesk on your PC, then retry.',
      actionLabel: 'Retry',
    );
  }
  if (lowerCode == 'forbidden' || lower.contains('permission denied')) {
    return const FriendlyError(
      'This feature is turned off for this phone. Enable it under Devices in PocketDesk on your PC.',
      actionLabel: 'OK',
    );
  }
  if (lowerCode == 'rate_limited' || lower.contains('too many')) {
    return const FriendlyError(
      'Too many attempts. Wait a minute, then try again.',
      actionLabel: 'Retry',
    );
  }
  if (lowerCode == 'pairing_failed' ||
      lower.contains('expired') ||
      lower.contains('wrong code') ||
      lower.contains('invalid code')) {
    return const FriendlyError(
      "That pairing code wasn't accepted. Check the 6-digit code on your PC (codes expire after 2 minutes) and try again.",
      actionLabel: 'Try again',
    );
  }
  if (lowerCode == 'timeout' ||
      lower.contains('did not respond') ||
      lower.contains('timed out')) {
    return const FriendlyError(
      "Your PC took too long to respond. Check that it isn't asleep and is on the same Wi-Fi, then try again.",
      actionLabel: 'Retry',
    );
  }
  if (lowerCode == 'unreachable' ||
      lower.contains('not reachable') ||
      lower.contains('socketexception') ||
      lower.contains('connection refused') ||
      lower.contains('network is unreachable') ||
      lower.contains('failed host lookup')) {
    return const FriendlyError(
      "Can't reach your PC. Make sure both devices are on the same Wi-Fi, PocketDesk is running on the PC, and Private firewall access is allowed.",
      actionLabel: 'Retry',
    );
  }
  if (lowerCode == 'closed' || lower.contains('closed the connection')) {
    return const FriendlyError(
      "Your PC disconnected. Make sure PocketDesk wasn't paused or closed on the PC, then retry.",
      actionLabel: 'Retry',
    );
  }
  if (lowerCode == 'not_available' || lower.contains('unavailable')) {
    return const FriendlyError(
      "That feature isn't available on this PC right now. Try again in a moment.",
    );
  }
  if (lowerCode == 'bad_response' || lower.contains('invalid pairing')) {
    return const FriendlyError(
      'Your PC sent an unexpected reply. Make sure PocketDesk is up to date on your PC and try again.',
      actionLabel: 'Retry',
    );
  }
  if (raw.trim().isEmpty ||
      lower.contains('exception:') ||
      lower.contains('error:')) {
    return const FriendlyError(
      'Could not connect to your PC. Check that both devices are on the same Wi-Fi and try again.',
      actionLabel: 'Retry',
    );
  }
  return FriendlyError(raw.trim(), actionLabel: 'Retry');
}

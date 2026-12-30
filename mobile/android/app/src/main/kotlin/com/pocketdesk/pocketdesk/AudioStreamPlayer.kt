package com.pocketdesk.pocketdesk

import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioTrack
import android.media.MediaCodec
import android.media.MediaFormat
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.ArrayDeque
import kotlin.math.max

/**
 * Low-latency Opus playback using Android's MediaCodec decoder and AudioTrack.
 * A tiny bounded packet queue drops old packets whenever decoding/playback
 * falls behind so audio stays close to live.
 */
class AudioStreamPlayer {
    companion object {
        private const val MAX_QUEUED_PACKETS = 4
    }

    private val lock = Object()
    private var codec: MediaCodec? = null
    private var track: AudioTrack? = null
    private var worker: Thread? = null
    @Volatile
    private var running = false
    @Volatile
    private var muted = false
    private val packets = ArrayDeque<ByteArray>()
    private val bufferInfo = MediaCodec.BufferInfo()

    fun start(sampleRate: Int, channels: Int) {
        stop()
        val ch = if (channels == 1) 1 else 2
        synchronized(lock) {
            val format = MediaFormat.createAudioFormat(
                MediaFormat.MIMETYPE_AUDIO_OPUS,
                sampleRate,
                ch,
            )
            format.setByteBuffer(
                "csd-0",
                ByteBuffer.wrap(buildOpusHead(ch, sampleRate)),
            )
            val decoder = MediaCodec.createDecoderByType(MediaFormat.MIMETYPE_AUDIO_OPUS)
            decoder.configure(format, null, null, 0)
            decoder.start()
            val channelMask = if (ch == 1) {
                AudioFormat.CHANNEL_OUT_MONO
            } else {
                AudioFormat.CHANNEL_OUT_STEREO
            }
            val minBuffer = AudioTrack.getMinBufferSize(
                sampleRate,
                channelMask,
                AudioFormat.ENCODING_PCM_16BIT,
            )
            val audioTrack = AudioTrack.Builder()
                .setAudioAttributes(
                    AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_MEDIA)
                        .setContentType(AudioAttributes.CONTENT_TYPE_MUSIC)
                        .build(),
                )
                .setAudioFormat(
                    AudioFormat.Builder()
                        .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                        .setSampleRate(sampleRate)
                        .setChannelMask(channelMask)
                        .build(),
                )
                .setBufferSizeInBytes(max(minBuffer, 4096) * 2)
                .setTransferMode(AudioTrack.MODE_STREAM)
                .build()
            audioTrack.play()
            audioTrack.setVolume(if (muted) 0f else 1f)
            codec = decoder
            track = audioTrack
            packets.clear()
            running = true
            val thread = Thread({ decodeLoop() }, "pocketdesk-audio-playback")
            thread.isDaemon = true
            worker = thread
            thread.start()
        }
    }

    fun feed(packet: ByteArray) {
        if (packet.isEmpty()) return
        synchronized(lock) {
            if (!running) return
            while (packets.size >= MAX_QUEUED_PACKETS) {
                packets.removeFirst()
            }
            packets.addLast(packet)
            lock.notifyAll()
        }
    }

    fun setMuted(value: Boolean) {
        muted = value
        synchronized(lock) {
            try {
                track?.setVolume(if (value) 0f else 1f)
            } catch (_: Exception) {
                // Track may be releasing.
            }
        }
    }

    fun stop() {
        val thread: Thread?
        synchronized(lock) {
            running = false
            packets.clear()
            lock.notifyAll()
            thread = worker
            worker = null
        }
        if (thread != null && thread !== Thread.currentThread()) {
            try {
                thread.join(500)
            } catch (_: InterruptedException) {
                Thread.currentThread().interrupt()
            }
        }
        val decoder: MediaCodec?
        val audioTrack: AudioTrack?
        synchronized(lock) {
            decoder = codec
            audioTrack = track
            codec = null
            track = null
        }
        if (decoder != null) {
            try {
                decoder.stop()
            } catch (_: Exception) {
                // Already stopped.
            }
            try {
                decoder.release()
            } catch (_: Exception) {
                // Already released.
            }
        }
        if (audioTrack != null) {
            try {
                audioTrack.pause()
                audioTrack.flush()
                audioTrack.release()
            } catch (_: Exception) {
                // Already released.
            }
        }
    }

    private fun decodeLoop() {
        while (running) {
            val decoder = synchronized(lock) { codec } ?: return
            val packet = synchronized(lock) {
                if (running && packets.isEmpty()) {
                    try {
                        lock.wait(5)
                    } catch (_: InterruptedException) {
                        Thread.currentThread().interrupt()
                        return
                    }
                }
                if (!running) return
                packets.pollFirst()
            }
            try {
                if (packet != null) {
                    val inputIndex = decoder.dequeueInputBuffer(10_000)
                    if (inputIndex >= 0) {
                        val buffer = decoder.getInputBuffer(inputIndex)
                        if (buffer != null) {
                            buffer.clear()
                            buffer.put(packet)
                            decoder.queueInputBuffer(
                                inputIndex,
                                0,
                                packet.size,
                                System.nanoTime() / 1000,
                                0,
                            )
                        }
                    }
                }
                drainOutput(decoder)
            } catch (_: Exception) {
                // Drop a bad packet and keep the stream alive.
            }
        }
    }

    private fun drainOutput(decoder: MediaCodec) {
        while (true) {
            val outIndex = try {
                decoder.dequeueOutputBuffer(bufferInfo, 0)
            } catch (_: Exception) {
                return
            }
            if (outIndex == MediaCodec.INFO_TRY_AGAIN_LATER) return
            if (outIndex == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) continue
            if (outIndex < 0) continue
            try {
                if (bufferInfo.size > 0) {
                    val output = decoder.getOutputBuffer(outIndex)
                    if (output != null) {
                        output.position(bufferInfo.offset)
                        output.limit(bufferInfo.offset + bufferInfo.size)
                        val pcm = ByteArray(bufferInfo.size)
                        output.get(pcm)
                        val audioTrack = synchronized(lock) { track }
                        if (audioTrack != null && running) {
                            audioTrack.write(pcm, 0, pcm.size)
                        }
                    }
                }
            } catch (_: Exception) {
                // Skip a broken decoded frame.
            } finally {
                try {
                    decoder.releaseOutputBuffer(outIndex, false)
                } catch (_: Exception) {
                    // Ignore.
                }
            }
        }
    }

    private fun buildOpusHead(channels: Int, sampleRate: Int): ByteArray {
        val head = ByteBuffer.allocate(19).order(ByteOrder.LITTLE_ENDIAN)
        head.put("OpusHead".toByteArray(Charsets.US_ASCII))
        head.put(1)
        head.put(channels.coerceIn(1, 2).toByte())
        head.putShort(0)
        head.putInt(sampleRate)
        head.putShort(0)
        head.put(0)
        return head.array()
    }
}

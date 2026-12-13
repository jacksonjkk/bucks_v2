package com.buckshots.signals;

import java.io.EOFException;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.security.SecureRandom;

/** Small RFC 6455 framing layer for the public, TLS-only market-data stream. */
public final class WebSocketFrames {
    private static final int MAX_FRAME = 1024 * 1024;
    private static final SecureRandom RANDOM = new SecureRandom();
    public static final class Frame {
        public final int opcode; public final boolean fin; public final byte[] data;
        Frame(int opcode, boolean fin, byte[] data) { this.opcode = opcode; this.fin = fin; this.data = data; }
    }
    private static int next(InputStream input) throws IOException {
        int value = input.read(); if (value < 0) throw new EOFException(); return value;
    }
    public static Frame read(InputStream input) throws IOException {
        int first = next(input), second = next(input);
        if ((first & 0x70) != 0 || (second & 0x80) != 0) throw new IOException("Unsupported WebSocket frame");
        int opcode = first & 15;
        if (!(opcode == 0 || opcode == 1 || opcode == 8 || opcode == 9 || opcode == 10)) throw new IOException("Unsupported WebSocket opcode");
        long length = second & 127;
        if (length == 126) length = (next(input) << 8) | next(input);
        else if (length == 127) {
            length = 0;
            for (int i = 0; i < 8; i++) {
                length = (length << 8) | next(input);
                if (length > MAX_FRAME || length < 0) throw new IOException("Oversized WebSocket frame");
            }
        }
        boolean fin = (first & 0x80) != 0;
        if (length > MAX_FRAME || (opcode >= 8 && (!fin || length > 125))) throw new IOException("Invalid WebSocket frame");
        byte[] bytes = new byte[(int) length];
        int offset = 0;
        while (offset < bytes.length) {
            int count = input.read(bytes, offset, bytes.length-offset);
            if (count < 0) throw new EOFException();
            offset += count;
        }
        return new Frame(opcode, fin, bytes);
    }
    public static synchronized void write(OutputStream output, int opcode, byte[] data) throws IOException {
        if (data.length > MAX_FRAME || (opcode >= 8 && data.length > 125)) throw new IOException("Oversized outgoing frame");
        output.write(0x80 | opcode);
        if (data.length < 126) output.write(0x80 | data.length);
        else if (data.length <= 65535) {
            output.write(0x80 | 126); output.write(data.length >>> 8); output.write(data.length & 255);
        } else {
            output.write(0x80 | 127);
            for (int i = 7; i >= 0; i--) output.write((int) ((long) data.length >>> (8*i)) & 255);
        }
        byte[] mask = new byte[4]; RANDOM.nextBytes(mask); output.write(mask);
        byte[] encoded = new byte[data.length];
        for (int i = 0; i < data.length; i++) encoded[i] = (byte) (data[i] ^ mask[i % 4]);
        output.write(encoded); output.flush();
    }
}

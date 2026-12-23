package com.buckshots.signals;

import org.json.JSONObject;
import java.io.BufferedInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.util.ArrayList;
import java.util.Base64;
import java.util.Collection;
import java.util.List;
import java.util.Locale;
import javax.net.ssl.SSLParameters;
import javax.net.ssl.SSLSocket;
import javax.net.ssl.SSLSocketFactory;

/** Public Deriv ticks only. No account credentials or trade commands. */
public final class LiveQuoteClient {
    public interface Listener {
        void onQuote(String symbol, double price, long epoch);
        void onState(boolean connected);
    }
    private final List<String> symbols = new ArrayList<>();
    private final Listener listener;
    private volatile boolean stopped;
    private volatile Socket socket;
    private Thread thread;
    public LiveQuoteClient(Collection<String> symbols, Listener listener) {
        for (String symbol : symbols) if (symbol.matches("frx[A-Z]{6}") && this.symbols.size() < 25) this.symbols.add(symbol);
        this.listener = listener;
    }
    public void start() {
        if (thread != null || symbols.isEmpty()) return;
        thread = new Thread(this::loop, "buckshots-quotes"); thread.start();
    }
    public void stop() {
        stopped = true;
        Socket activeSocket = socket;
        if (activeSocket != null) {
            Thread closer = new Thread(() -> {
                try { activeSocket.close(); } catch (IOException ignored) {}
            }, "buckshots-quotes-close");
            closer.setDaemon(true);
            closer.start();
        }
        Thread reader = thread;
        if (reader != null) reader.interrupt();
    }
    private void loop() {
        long retry = 2000;
        while (!stopped) {
            try { stream(); retry = 2000; }
            catch (Exception ignored) { /* A failed stream never supplies a synthetic price. */ }
            finally {
                try { if (socket != null) socket.close(); } catch (IOException ignored) {}
                if (!stopped) listener.onState(false);
            }
            if (!stopped) try { Thread.sleep(retry); retry = Math.min(30000, retry * 2); }
            catch (InterruptedException ignored) { return; }
        }
    }
    private void stream() throws Exception {
        String host = "api.derivws.com";
        Socket transport = new Socket(); socket = transport;
        transport.connect(new InetSocketAddress(host, 443), 10000);
        if (stopped) { transport.close(); return; }
        SSLSocket tls = (SSLSocket) ((SSLSocketFactory) SSLSocketFactory.getDefault()).createSocket(transport, host, 443, true);
        socket = tls;
        SSLParameters parameters = tls.getSSLParameters(); parameters.setEndpointIdentificationAlgorithm("HTTPS");
        tls.setSSLParameters(parameters); tls.setSoTimeout(25000); tls.startHandshake();
        BufferedInputStream input = new BufferedInputStream(tls.getInputStream());
        OutputStream output = tls.getOutputStream();
        byte[] random = new byte[16]; new SecureRandom().nextBytes(random);
        String key = Base64.getEncoder().encodeToString(random);
        String handshake = "GET /trading/v1/options/ws/public HTTP/1.1\r\nHost: " + host
                + "\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: " + key
                + "\r\nSec-WebSocket-Version: 13\r\n\r\n";
        output.write(handshake.getBytes(StandardCharsets.US_ASCII)); output.flush();
        ByteArrayOutputStream headers = new ByteArrayOutputStream();
        int terminator = 0;
        while (terminator != 0x0d0a0d0a) {
            int value = input.read(); if (value < 0) throw new IOException("Quote connection closed");
            headers.write(value); terminator = (terminator << 8) | value;
            if (headers.size() > 16384) throw new IOException("Invalid quote handshake");
        }
        String response = new String(headers.toByteArray(), StandardCharsets.US_ASCII);
        if (!response.startsWith("HTTP/1.1 101 ")) throw new IOException("Quote upgrade refused");
        String accept = Base64.getEncoder().encodeToString(MessageDigest.getInstance("SHA-1")
                .digest((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").getBytes(StandardCharsets.US_ASCII)));
        boolean verified = false;
        for (String line : response.split("\r\n")) if (line.toLowerCase(Locale.US).startsWith("sec-websocket-accept:")) {
            verified = accept.equals(line.substring(line.indexOf(':')+1).trim());
        }
        if (!verified) throw new IOException("Quote handshake verification failed");
        for (String symbol : symbols) {
            String request = new JSONObject().put("ticks", symbol).put("subscribe", 1).toString();
            WebSocketFrames.write(output, 1, request.getBytes(StandardCharsets.UTF_8));
        }
        if (stopped) return;
        listener.onState(true);
        ByteArrayOutputStream fragments = new ByteArrayOutputStream();
        boolean fragmented = false;
        while (!stopped) {
            WebSocketFrames.Frame frame = WebSocketFrames.read(input);
            if (frame.opcode == 8) { WebSocketFrames.write(output, 8, frame.data); return; }
            if (frame.opcode == 9) { WebSocketFrames.write(output, 10, frame.data); continue; }
            if (frame.opcode == 10) continue;
            if ((frame.opcode == 0 && !fragmented) || (frame.opcode == 1 && fragmented)) throw new IOException("Invalid quote fragments");
            fragments.write(frame.data);
            if (fragments.size() > 1024 * 1024) throw new IOException("Quote message too large");
            if (!frame.fin) { fragmented = true; continue; }
            fragmented = false;
            JSONObject message = new JSONObject(new String(fragments.toByteArray(), StandardCharsets.UTF_8));
            fragments.reset();
            if (message.has("error")) throw new IOException("Quote subscription unavailable");
            JSONObject tick = message.optJSONObject("tick");
            if (tick == null) continue;
            double quote = tick.optDouble("quote", Double.NaN);
            long epoch = tick.optLong("epoch", 0);
            String symbol = tick.optString("symbol");
            if (Double.isFinite(quote) && quote > 0 && epoch > 0 && symbols.contains(symbol) && !stopped) listener.onQuote(symbol, quote, epoch);
        }
    }
}

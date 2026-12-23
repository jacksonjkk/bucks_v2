package com.buckshots.signals;

import org.json.JSONArray;
import org.json.JSONObject;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Read-only API access. The app cannot sync, replay, or place orders. */
public final class SignalRepository {
    public static final class Feed {
        public final List<Signal> signals = new ArrayList<>();
        public final Map<String, Long> candles = new LinkedHashMap<>();
        public String mode = "signals";
        public long fetchedAt;
    }
    public static String normalizeUrl(String input, boolean allowHttp) {
        try {
            URI uri = new URI(input.trim());
            String scheme = uri.getScheme();
            if (!("https".equalsIgnoreCase(scheme) || (allowHttp && "http".equalsIgnoreCase(scheme)))
                    || uri.getHost() == null || uri.getUserInfo() != null || uri.getQuery() != null || uri.getFragment() != null) {
                throw new IllegalArgumentException();
            }
            String value = uri.toString();
            while (value.endsWith("/")) value = value.substring(0, value.length() - 1);
            return value;
        } catch (Exception exc) {
            throw new IllegalArgumentException(allowHttp ? "Enter a server URL, for example http://192.168.1.10:8001" : "Enter a valid HTTPS server URL.");
        }
    }
    public Feed fetch(String base) throws Exception {
        JSONObject status = get(base + "/api/status");
        JSONObject payload = get(base + "/api/signals?limit=200");
        Feed feed = new Feed();
        feed.mode = status.optString("mode", "signals");
        JSONArray pairs = status.optJSONArray("symbols");
        if (pairs != null) for (int i = 0; i < pairs.length(); i++) {
            JSONObject pair = pairs.getJSONObject(i);
            JSONObject m15 = pair.optJSONObject("m15");
            String symbol = pair.optString("symbol");
            if (symbol.matches("frx[A-Z]{6}")) feed.candles.put(symbol, m15 == null ? 0L : m15.optLong("last_epoch", 0));
        }
        Map<String, Signal> unique = new LinkedHashMap<>();
        JSONArray rows = payload.optJSONArray("signals");
        if (rows == null) throw new IllegalStateException("The server returned an invalid signal feed.");
        for (int i = 0; i < rows.length(); i++) {
            Signal signal = new Signal(rows.getJSONObject(i));
            if (!signal.id.isEmpty() && signal.symbol.matches("frx[A-Z]{6}") && (signal.side.equals("BUY") || signal.side.equals("SELL"))) unique.put(signal.id, signal);
        }
        feed.signals.addAll(unique.values());
        feed.signals.sort((a, b) -> Long.compare(b.opened, a.opened));
        feed.fetchedAt = System.currentTimeMillis() / 1000;
        return feed;
    }
    private JSONObject get(String address) throws Exception {
        HttpURLConnection connection = (HttpURLConnection) new URI(address).toURL().openConnection();
        // Generous read timeout: free-tier hosts (Render) sleep when idle and
        // can take up to ~60s to wake and answer the first request.
        connection.setConnectTimeout(15000); connection.setReadTimeout(65000);
        connection.setInstanceFollowRedirects(false);
        connection.setRequestProperty("Accept", "application/json");
        connection.setRequestProperty("Cache-Control", "no-cache");
        try {
            int status = connection.getResponseCode();
            if (status != 200) throw new IllegalStateException("Server returned HTTP " + status + ". Check the server address.");
            try (InputStream stream = connection.getInputStream(); ByteArrayOutputStream bytes = new ByteArrayOutputStream()) {
                byte[] buffer = new byte[8192]; int count;
                while ((count = stream.read(buffer)) != -1) {
                    if (bytes.size() + count > 4 * 1024 * 1024) throw new IllegalStateException("Signal response is too large.");
                    bytes.write(buffer, 0, count);
                }
                return new JSONObject(new String(bytes.toByteArray(), StandardCharsets.UTF_8));
            }
        } finally { connection.disconnect(); }
    }
}

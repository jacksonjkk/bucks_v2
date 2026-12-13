package com.buckshots.signals;

import org.json.JSONObject;
import java.time.Instant;
import java.util.Locale;

public final class Signal {
    public final String id, symbol, pair, side, status, setup, grade;
    public final Double entry, tp, sl, rr, result;
    public final long opened, closed;

    public Signal(JSONObject row) {
        id = row.optString("id"); symbol = row.optString("symbol");
        String raw = symbol.startsWith("frx") ? symbol.substring(3) : symbol;
        pair = raw.length() == 6 ? raw.substring(0, 3) + " / " + raw.substring(3) : raw;
        side = row.optString("side", "BUY"); status = row.optString("status", "CLOSED");
        setup = row.optString("setup", "SMC"); grade = row.optString("grade", "");
        entry = number(row, "entry"); tp = number(row, "tp"); sl = number(row, "sl");
        rr = number(row, "rr"); result = number(row, "raw_r");
        opened = row.optLong("opened_epoch", epoch(row.optString("opened_at")));
        closed = row.optLong("closed_epoch", epoch(row.optString("closed_at")));
    }
    private static long epoch(String value) {
        try { return Instant.parse(value).getEpochSecond(); } catch (Exception ignored) { return 0; }
    }
    private static Double number(JSONObject row, String key) {
        double value = row.optDouble(key, Double.NaN);
        return Double.isFinite(value) ? value : null;
    }
    public boolean buy() { return "BUY".equals(side); }
    public boolean active() { return FeedPolicy.active(status); }
    public String price(Double value) {
        return value == null ? "—" : String.format(Locale.US, symbol.contains("JPY") ? "%.3f" : "%.5f", value);
    }
}

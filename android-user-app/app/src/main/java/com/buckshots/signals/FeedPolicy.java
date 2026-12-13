package com.buckshots.signals;

/** Presentation rules; price ticks never change the backend's trade outcome. */
public final class FeedPolicy {
    private FeedPolicy() {}
    public static boolean freshQuote(long epoch, long now) {
        return epoch > 0 && now - epoch >= -5 && now - epoch <= 30;
    }
    public static boolean freshCandles(long openEpoch, long now) {
        return openEpoch > 0 && now - openEpoch >= -60 && now - openEpoch <= 35 * 60;
    }
    public static String status(String status) {
        if ("OPEN".equals(status)) return "ACTIVE";
        if ("TP".equals(status)) return "TP HIT";
        if ("SL".equals(status)) return "SL HIT";
        if ("BE".equals(status)) return "BREAK EVEN";
        if ("PENDING".equals(status)) return "PENDING";
        if ("CANCELLED".equals(status)) return "CANCELLED";
        if ("EXPIRED".equals(status)) return "EXPIRED";
        return "CLOSED";
    }
    public static boolean active(String status) {
        return "OPEN".equals(status) || "PENDING".equals(status);
    }
}

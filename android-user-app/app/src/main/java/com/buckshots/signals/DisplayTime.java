package com.buckshots.signals;

import java.time.DateTimeException;
import java.time.Instant;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.util.Locale;

public final class DisplayTime {
    private DisplayTime() {}
    public static String format(long epoch, ZoneId zone) {
        if (epoch <= 0) return "—";
        try {
            return DateTimeFormatter.ofPattern("dd MMM · HH:mm", Locale.getDefault())
                    .withZone(zone).format(Instant.ofEpochSecond(epoch));
        } catch (DateTimeException | ArithmeticException invalid) {
            return "—";
        }
    }
}

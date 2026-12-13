package com.buckshots.signals;

import java.util.Locale;

/** Local search: currency separators do not matter and all query words must match. */
public final class SignalSearch {
    private SignalSearch() {}
    private static String normalized(String value) {
        return value == null ? "" : value.toUpperCase(Locale.ROOT).replaceAll("[^A-Z0-9+]", "");
    }
    private static boolean matches(String query, String source) {
        if (query == null || query.trim().isEmpty()) return true;
        String haystack = normalized(source);
        for (String word : query.trim().split("\\s+")) {
            String token = normalized(word);
            if (!token.isEmpty() && !haystack.contains(token)) return false;
        }
        return true;
    }
    public static boolean pair(String query, String symbol) {
        return matches(query, symbol);
    }
    public static boolean signal(String query, String symbol, String side, String setup, String grade, String status) {
        String direction = "BUY".equals(side) ? "LONG" : "SELL".equals(side) ? "SHORT" : "";
        return matches(query, String.join(" ", symbol == null ? "" : symbol, side == null ? "" : side,
                setup == null ? "" : setup, grade == null ? "" : grade, status == null ? "" : status,
                FeedPolicy.status(status), direction));
    }
}

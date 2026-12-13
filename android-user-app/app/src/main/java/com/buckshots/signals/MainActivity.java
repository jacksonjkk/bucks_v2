package com.buckshots.signals;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.ApplicationInfo;
import android.content.res.ColorStateList;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.text.Editable;
import android.text.TextWatcher;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputMethodManager;
import android.widget.EditText;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;
import org.json.JSONObject;
import java.time.ZoneId;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Android client for signal consumers. Admin endpoints are never called. */
public final class MainActivity extends Activity {
    private static final int BG = 0xff0b1016, CARD = 0xff141c26, LINE = 0xff273241;
    private static final int TEXT = 0xffeef3f9, MUTED = 0xff92a1b4, GREEN = 0xff49e3ac, RED = 0xffff7990;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final ExecutorService executor = Executors.newSingleThreadExecutor();
    private final SignalRepository repository = new SignalRepository();
    private final Map<String, Quote> quotes = new HashMap<>();
    private final Map<String, List<TextView>> quoteViews = new HashMap<>();
    private final List<TextView> navigation = new ArrayList<>();
    private final Map<String, TextView> summaryValues = new HashMap<>();
    private final Map<String, TextView> filterTabs = new HashMap<>();
    private SharedPreferences prefs;
    private SignalRepository.Feed feed;
    private LinearLayout root, content;
    private TextView connection, feedNotice;
    private ScrollView scroll;
    private LinearLayout results;
    private TextView resultCount;
    private EditText searchInput;
    private String server = "", page = "Signals", filter = "All", lastError = "";
    private String signalQuery = "", watchQuery = "";
    private boolean foreground, fetching, preview, quotesConnected, quotePaintPending, destroyed;
    private int generation, quoteGeneration;
    private LiveQuoteClient quoteClient;
    private Set<String> subscribed = new LinkedHashSet<>();
    private static final class Quote {
        final double value; final long epoch;
        Quote(double value, long epoch) { this.value = value; this.epoch = epoch; }
    }

    @Override public void onCreate(Bundle saved) {
        super.onCreate(saved);
        getWindow().setStatusBarColor(BG); getWindow().setNavigationBarColor(BG);
        getWindow().setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE);
        prefs = getSharedPreferences("buckshots", MODE_PRIVATE);
        server = prefs.getString("server", ""); filter = prefs.getString("filter", "All");
        preview = prefs.getBoolean("preview", false);
        if (saved != null) {
            page = saved.getString("page", "Signals");
            filter = saved.getString("filter", "All");
            signalQuery = saved.getString("signalQuery", "");
            watchQuery = saved.getString("watchQuery", "");
        }
        // Only development builds accept setup instructions from the ADB helper.
        if (saved == null && (getApplicationInfo().flags & ApplicationInfo.FLAG_DEBUGGABLE) != 0) {
            String debugServer = getIntent().getStringExtra("debug_server");
            getIntent().removeExtra("debug_server");
            if (debugServer != null) try {
                server = SignalRepository.normalizeUrl(debugServer, true); preview = false;
                prefs.edit().putString("server", server).putBoolean("preview", false).apply();
            } catch (IllegalArgumentException ignored) {}
        }
        root = column(); root.setBackgroundColor(BG); root.setFocusableInTouchMode(true);
        root.setOnApplyWindowInsetsListener((v, insets) -> {
            root.setPadding(0, insets.getSystemWindowInsetTop(), 0, insets.getSystemWindowInsetBottom());
            return insets.consumeSystemWindowInsets();
        });
        setContentView(root);
        header();
        scroll = new ScrollView(this); scroll.setFillViewport(true); scroll.setClipToPadding(false);
        content = column(); content.setPadding(dp(20), dp(14), dp(20), dp(28));
        scroll.addView(content); root.addView(scroll, new LinearLayout.LayoutParams(-1, 0, 1));
        bottomNavigation();
        if (preview) loadPreview();
        render();
        if (saved != null) {
            int offset = saved.getInt("scroll", 0);
            scroll.post(() -> { if (!destroyed) scroll.scrollTo(0, offset); });
        }
    }
    @Override protected void onResume() {
        super.onResume(); foreground = true;
        main.post(poll); main.post(clock);
        if (feed != null && !preview) startQuotes();
    }
    @Override protected void onPause() {
        foreground = false; main.removeCallbacks(poll); main.removeCallbacks(clock); stopQuotes();
        super.onPause();
    }
    @Override protected void onSaveInstanceState(Bundle state) {
        state.putString("page", page); state.putString("filter", filter);
        state.putString("signalQuery", signalQuery); state.putString("watchQuery", watchQuery);
        state.putInt("scroll", scroll == null ? 0 : scroll.getScrollY());
        super.onSaveInstanceState(state);
    }
    @Override protected void onDestroy() {
        destroyed = true; foreground = false; stopQuotes();
        main.removeCallbacksAndMessages(null); executor.shutdownNow();
        super.onDestroy();
    }
    private final Runnable poll = new Runnable() {
        @Override public void run() { if (!foreground) return; refresh(); main.postDelayed(this, 15000); }
    };
    private final Runnable clock = new Runnable() {
        @Override public void run() { if (!foreground) return; paintQuotes(); paintConnection(); main.postDelayed(this, 1000); }
    };

    private void header() {
        LinearLayout row = row(); row.setPadding(dp(20), dp(16), dp(20), dp(14));
        TextView monogram = text("B", 23, BG); monogram.setGravity(Gravity.CENTER);
        monogram.setTypeface(null, Typeface.BOLD); monogram.setBackground(shape(GREEN, 13, 0));
        row.addView(monogram, new LinearLayout.LayoutParams(dp(44), dp(44)));
        LinearLayout title = column(); title.setPadding(dp(12), 0, 0, 0);
        TextView name = text("BUCKSHOTS", 14, TEXT); name.setTypeface(null, Typeface.BOLD); name.setLetterSpacing(.16f);
        title.addView(name); connection = text("SIGNAL ROOM", 10, MUTED); connection.setLetterSpacing(.08f);
        title.addView(connection); row.addView(title, new LinearLayout.LayoutParams(0, -2, 1));
        TextView refresh = action("↻", false, v -> refresh()); refresh.setTextSize(25);
        refresh.setContentDescription("Refresh signals"); row.addView(refresh, new LinearLayout.LayoutParams(dp(44), dp(44)));
        root.addView(row); root.addView(divider());
    }
    private void bottomNavigation() {
        root.addView(divider());
        LinearLayout nav = row(); nav.setPadding(dp(10), dp(6), dp(10), dp(6));
        for (String name : Arrays.asList("Signals", "Watchlist", "Settings")) {
            TextView item = action(name, false, v -> { hideKeyboard(); root.requestFocus(); page = name; render(); scroll.scrollTo(0, 0); });
            item.setTag(name); item.setTextSize(12); navigation.add(item);
            nav.addView(item, new LinearLayout.LayoutParams(0, dp(50), 1));
        }
        root.addView(nav);
    }
    private void render() {
        searchInput = null;
        content.removeAllViews(); quoteViews.clear(); summaryValues.clear(); filterTabs.clear(); feedNotice = null;
        results = null; resultCount = null;
        for (TextView item : navigation) item.setTextColor(page.equals(item.getTag()) ? GREEN : MUTED);
        if (page.equals("Settings")) settings();
        else if (page.equals("Watchlist")) watchlist();
        else signals();
        paintConnection(); paintQuotes();
    }
    private void heading(String eyebrow, String title, String subtitle) {
        TextView label = text(eyebrow, 10, GREEN); label.setLetterSpacing(.16f); add(label, 0, 12);
        TextView h = text(title, 30, TEXT); h.setTypeface(null, Typeface.BOLD); add(h, 0, 8);
        TextView sub = text(subtitle, 13, MUTED); sub.setLineSpacing(dp(3), 1); add(sub, 0, 22);
    }
    private void signals() {
        heading("YOUR EDGE, AT A GLANCE", "The signal room", "Clear entries. Defined targets. No charts.");
        if (feed == null) {
            empty("Connect your feed", "Receive your signal cards here, with entry, take-profit and stop-loss levels.");
            add(action(fetching ? "Connecting…" : "Connect server", true, v -> serverDialog()), 14, 8);
            add(action("Preview the app", false, v -> enablePreview()), 0, 8);
            if (!lastError.isEmpty()) add(text(lastError, 12, RED), 8, 0);
            return;
        }
        feedNotice = text("", 11, MUTED); feedNotice.setPadding(dp(12), dp(11), dp(12), dp(11));
        feedNotice.setBackground(shape(CARD, 10, LINE)); add(feedNotice, 0, 18);
        int active = 0; for (Signal s : feed.signals) if (s.active()) active++;
        LinearLayout summary = row();
        summary.addView(metric(String.valueOf(feed.signals.size()), "SIGNALS"), new LinearLayout.LayoutParams(0, -2, 1));
        summary.addView(metric(String.valueOf(active), "ACTIVE"), new LinearLayout.LayoutParams(0, -2, 1));
        summary.addView(metric(String.valueOf(feed.signals.size()-active), "CLOSED"), new LinearLayout.LayoutParams(0, -2, 1));
        add(summary, 0, 22);
        searchField(false);
        LinearLayout tabs = row(); tabs.setPadding(dp(4), dp(4), dp(4), dp(4)); tabs.setBackground(shape(CARD, 12, 0));
        for (String name : Arrays.asList("All", "Active", "Closed")) {
            TextView tab = action(name, false, v -> {
                filter = name; prefs.edit().putString("filter", filter).apply(); hideKeyboard(); updateFilterTabs(); renderSignalResults();
            });
            filterTabs.put(name, tab);
            tabs.addView(tab, new LinearLayout.LayoutParams(0, dp(40), 1));
        }
        add(tabs, 0, 18);
        resultCount = text("", 11, MUTED); add(resultCount, 0, 12);
        results = column(); add(results, 0, 0);
        updateFilterTabs(); renderSignalResults();
        TextView footer = text("Quotes update independently. Trade status comes from the signal engine.", 11, MUTED);
        footer.setGravity(Gravity.CENTER); add(footer, 10, 0);
    }
    private LinearLayout signalCard(Signal s) {
        LinearLayout card = column(); card.setPadding(dp(17), dp(17), dp(17), dp(15));
        card.setBackground(shape(CARD, 18, LINE));
        LinearLayout top = row();
        TextView direction = pill(s.buy() ? "↗  BUY" : "↘  SELL", s.buy() ? GREEN : RED,
                s.buy() ? 0xff183d32 : 0xff3c2530); top.addView(direction);
        TextView stamp = text(time(s.opened), 10, MUTED); stamp.setGravity(Gravity.END);
        top.addView(stamp, new LinearLayout.LayoutParams(0, -2, 1)); card.addView(top);
        LinearLayout pairRow = row(); pairRow.setPadding(0, dp(14), 0, dp(4));
        TextView pair = text(s.pair, 24, TEXT); pair.setTypeface(null, Typeface.BOLD);
        pairRow.addView(pair, new LinearLayout.LayoutParams(0, -2, 1));
        TextView status = text(FeedPolicy.status(s.status), 10, s.active() ? GREEN : "SL".equals(s.status) ? RED : MUTED);
        status.setTypeface(null, Typeface.BOLD); pairRow.addView(status); card.addView(pairRow);
        TextView model = text(s.setup + (s.grade.isEmpty() ? "" : "  ·  " + s.grade)
                + (s.rr == null ? "" : String.format(Locale.US, "  ·  1:%.1f R/R", s.rr)), 11, MUTED);
        card.addView(model);
        LinearLayout levels = row(); levels.setPadding(0, dp(20), 0, dp(17));
        levels.addView(level("ENTRY", s.price(s.entry), TEXT), new LinearLayout.LayoutParams(0, -2, 1));
        levels.addView(level("TAKE PROFIT", s.price(s.tp), GREEN), new LinearLayout.LayoutParams(0, -2, 1));
        levels.addView(level("STOP LOSS", s.price(s.sl), RED), new LinearLayout.LayoutParams(0, -2, 1));
        card.addView(levels); card.addView(divider());
        LinearLayout market = row(); market.setPadding(0, dp(13), 0, dp(12));
        market.addView(text("Market price", 11, MUTED));
        TextView quote = text("Waiting for quote", 12, MUTED); quote.setGravity(Gravity.END);
        market.addView(quote, new LinearLayout.LayoutParams(0, -2, 1)); registerQuote(s.symbol, quote); card.addView(market);
        LinearLayout bottom = row();
        String note = preview ? "SAMPLE SIGNAL" : "SIGNAL";
        if (!s.active()) note += s.result == null ? " · CLOSED" : String.format(Locale.US, " · %+.2fR", s.result);
        TextView foot = text(note, 9, MUTED); foot.setLetterSpacing(.06f);
        bottom.addView(foot, new LinearLayout.LayoutParams(0, -2, 1));
        TextView share = action("Share  ↗", false, v -> share(s)); share.setTextSize(11);
        bottom.addView(share, new LinearLayout.LayoutParams(dp(78), dp(36))); card.addView(bottom);
        return card;
    }
    private void watchlist() {
        heading("MARKET WATCH", "Your pairs", "Current Deriv prices for the pairs in your signal feed.");
        if (feed == null || feed.candles.isEmpty()) { empty("No pairs connected", "Connect your signal server in Settings to load your pairs."); return; }
        if (preview) add(text("PREVIEW · SAMPLE PRICES", 11, GREEN), 0, 14);
        searchField(true);
        resultCount = text("", 11, MUTED); add(resultCount, 0, 12);
        results = column(); add(results, 0, 0);
        renderWatchlistResults();
        add(text("A delayed or unavailable quote is never shown as a live price.", 11, MUTED), 12, 0);
    }
    private void renderWatchlistResults() {
        if (results == null || feed == null || !page.equals("Watchlist")) return;
        results.removeAllViews(); quoteViews.clear();
        int shown = 0;
        for (Map.Entry<String, Long> entry : feed.candles.entrySet()) {
            if (!SignalSearch.pair(watchQuery, entry.getKey())) continue;
            LinearLayout item = row(); item.setPadding(dp(16), dp(18), dp(16), dp(18)); item.setBackground(shape(CARD, 12, LINE));
            String raw = entry.getKey().substring(3);
            TextView name = text(raw.substring(0,3)+" / "+raw.substring(3), 17, TEXT); name.setTypeface(null, Typeface.BOLD);
            item.addView(name, new LinearLayout.LayoutParams(0, -2, 1));
            TextView quote = text("Waiting…", 13, MUTED); quote.setGravity(Gravity.END); item.addView(quote); registerQuote(entry.getKey(), quote);
            addResult(item, 10); shown++;
        }
        resultCount.setText(shown + " of " + feed.candles.size() + " pairs");
        if (shown == 0) results.addView(emptyCard("No matching pairs", "Try EURUSD, EUR/USD or a currency such as GBP."));
        paintQuotes();
    }
    private void renderSignalResults() {
        if (results == null || feed == null || !page.equals("Signals")) return;
        results.removeAllViews(); quoteViews.clear();
        int shown = 0, eligible = 0, active = 0;
        for (Signal signal : feed.signals) {
            if (signal.active()) active++;
            if ((filter.equals("Active") && !signal.active()) || (filter.equals("Closed") && signal.active())) continue;
            eligible++;
            if (!SignalSearch.signal(signalQuery, signal.symbol, signal.side, signal.setup, signal.grade, signal.status)) continue;
            addResult(signalCard(signal), 14); shown++;
        }
        summaryValues.get("SIGNALS").setText(String.valueOf(feed.signals.size()));
        summaryValues.get("ACTIVE").setText(String.valueOf(active));
        summaryValues.get("CLOSED").setText(String.valueOf(feed.signals.size()-active));
        resultCount.setText(shown + " of " + eligible + " signals · " + filter);
        if (shown == 0) {
            boolean searching = !signalQuery.trim().isEmpty();
            results.addView(emptyCard(searching ? "No matching signals" : filter.equals("Active") ? "Waiting for the next setup" : "No signals here yet",
                    searching ? "Try another pair, BUY/SELL, setup or status. Search also follows the selected All / Active / Closed filter."
                            : "New signals appear after the engine confirms a setup. Past trades remain in Closed."));
        }
        paintQuotes();
    }
    private void addResult(View view, int bottom) {
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(-1, -2); params.bottomMargin = dp(bottom);
        results.addView(view, params);
    }
    private void updateFilterTabs() {
        for (Map.Entry<String, TextView> entry : filterTabs.entrySet()) {
            boolean selected = filter.equals(entry.getKey());
            entry.getValue().setTextColor(selected ? TEXT : MUTED);
            entry.getValue().setBackground(shape(selected ? 0xff293747 : Color.TRANSPARENT, 9, 0));
            entry.getValue().setSelected(selected);
        }
    }
    private void searchField(boolean watchlist) {
        LinearLayout bar = row(); bar.setPadding(dp(10), dp(2), dp(2), dp(2));
        bar.setBackground(shape(CARD, 13, LINE)); bar.setMinimumHeight(dp(52));
        ImageView icon = new ImageView(this); icon.setImageResource(android.R.drawable.ic_menu_search);
        icon.setImageTintList(ColorStateList.valueOf(MUTED)); icon.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        bar.addView(icon, new LinearLayout.LayoutParams(dp(22), dp(22)));
        EditText input = new EditText(this); input.setSingleLine(true); input.setTextSize(14);
        searchInput = input;
        input.setTextColor(TEXT); input.setHintTextColor(MUTED); input.setBackgroundColor(Color.TRANSPARENT);
        input.setPadding(dp(10), dp(8), dp(4), dp(8)); input.setSelectAllOnFocus(false);
        input.setHint(watchlist ? "Search pairs, e.g. EUR/USD" : "Search pairs, BUY/SELL, setup…");
        input.setContentDescription(watchlist ? "Search watchlist pairs" : "Search signals by pair, direction, setup, grade or status");
        input.setInputType(android.text.InputType.TYPE_CLASS_TEXT | android.text.InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        input.setImeOptions(EditorInfo.IME_ACTION_SEARCH);
        input.setText(watchlist ? watchQuery : signalQuery);
        bar.addView(input, new LinearLayout.LayoutParams(0, -2, 1));
        TextView clear = action("×", false, v -> input.setText("")); clear.setTextSize(22); clear.setContentDescription("Clear search");
        clear.setVisibility(input.length() == 0 ? View.GONE : View.VISIBLE);
        bar.addView(clear, new LinearLayout.LayoutParams(dp(48), dp(48)));
        input.addTextChangedListener(new TextWatcher() {
            @Override public void beforeTextChanged(CharSequence s, int start, int count, int after) {}
            @Override public void onTextChanged(CharSequence s, int start, int before, int count) {
                if (destroyed || searchInput != input || !page.equals(watchlist ? "Watchlist" : "Signals")) return;
                if (watchlist) watchQuery = s.toString(); else signalQuery = s.toString();
                clear.setVisibility(s.length() == 0 ? View.GONE : View.VISIBLE);
                if (watchlist) renderWatchlistResults(); else renderSignalResults();
            }
            @Override public void afterTextChanged(Editable s) {}
        });
        input.setOnEditorActionListener((view, action, event) -> {
            if (action == EditorInfo.IME_ACTION_SEARCH) { hideKeyboard(); return true; }
            return false;
        });
        add(bar, 0, 14);
    }
    private void hideKeyboard() {
        InputMethodManager keyboard = (InputMethodManager) getSystemService(INPUT_METHOD_SERVICE);
        View focus = getCurrentFocus();
        if (keyboard != null && focus != null) keyboard.hideSoftInputFromWindow(focus.getWindowToken(), 0);
    }
    private void settings() {
        heading("MAKE IT YOURS", "Settings", "Your connection and feed details.");
        LinearLayout card = column(); card.setPadding(dp(18), dp(18), dp(18), dp(18)); card.setBackground(shape(CARD, 16, LINE));
        card.addView(text("SIGNAL SERVER", 10, MUTED));
        TextView address = text(server.isEmpty() ? "Not connected" : server, 15, TEXT); address.setPadding(0, dp(10), 0, dp(14)); card.addView(address);
        card.addView(action("Change server", true, v -> serverDialog())); add(card, 0, 18);
        add(text("Market data", 15, TEXT), 0, 6);
        add(text("Live quotes from Deriv. Signals refresh every 15 seconds while the app is open.", 12, MUTED), 0, 18);
        add(text("Signal delivery", 15, TEXT), 0, 6);
        add(text(preview ? "Preview: all cards and prices are samples." : "Strategy signals with entry, target, stop-loss and status updates.", 12, MUTED), 0, 18);
        add(action(preview ? "Exit preview" : "Preview the interface", false, v -> {
            if (preview) { preview = false; generation++; feed = null; quotes.clear(); prefs.edit().putBoolean("preview", false).apply(); render(); refresh(); }
            else enablePreview();
        }), 0, 18);
        add(text("BUCKSHOTS SIGNALS  ·  ANDROID 0.1.2", 10, MUTED), 12, 0);
    }
    private void refresh() {
        if (preview || server.isEmpty() || fetching || !foreground || destroyed || executor.isShutdown()) return;
        fetching = true; final int requestGeneration = generation; final String address = server;
        paintConnection();
        executor.execute(() -> {
            try {
                SignalRepository.Feed response = repository.fetch(address);
                main.post(() -> {
                    fetching = false;
                    if (destroyed || isDestroyed() || !foreground) return;
                    if (requestGeneration != generation) { refresh(); return; }
                    int offset = scroll.getScrollY(); boolean firstFeed = feed == null; feed = response; lastError = "";
                    startQuotes();
                    // Keep search input/cursor/keyboard attached during automatic refresh.
                    if (!firstFeed && results != null && page.equals("Signals")) renderSignalResults();
                    else if (!firstFeed && results != null && page.equals("Watchlist")) renderWatchlistResults();
                    else if (!page.equals("Settings")) render();
                    paintConnection();
                    scroll.post(() -> { if (!destroyed) scroll.scrollTo(0, offset); });
                });
            } catch (Exception exc) {
                main.post(() -> {
                    fetching = false;
                    if (destroyed || isDestroyed() || !foreground) return;
                    if (requestGeneration != generation) { refresh(); return; }
                    lastError = "Cannot reach your signal server. Check its address and your connection.";
                    if (feed == null) render(); else paintConnection();
                });
            }
        });
    }
    private void startQuotes() {
        if (!foreground || destroyed || preview || feed == null) return;
        Set<String> symbols = new LinkedHashSet<>(feed.candles.keySet());
        for (Signal s : feed.signals) symbols.add(s.symbol);
        if (symbols.equals(subscribed) && quoteClient != null) return;
        stopQuotes(); subscribed = symbols; final int current = quoteGeneration;
        quoteClient = new LiveQuoteClient(symbols, new LiveQuoteClient.Listener() {
            @Override public void onQuote(String symbol, double price, long epoch) {
                main.post(() -> {
                    if (!foreground || current != quoteGeneration) return;
                    Quote previous = quotes.get(symbol);
                    if (previous == null || epoch >= previous.epoch) quotes.put(symbol, new Quote(price, epoch));
                    if (!quotePaintPending) {
                        quotePaintPending = true;
                        main.postDelayed(() -> { quotePaintPending = false; if (foreground) paintQuotes(); }, 250);
                    }
                });
            }
            @Override public void onState(boolean connected) {
                main.post(() -> { if (foreground && current == quoteGeneration) { quotesConnected = connected; paintQuotes(); paintConnection(); } });
            }
        });
        quoteClient.start();
    }
    private void stopQuotes() {
        quoteGeneration++; if (quoteClient != null) quoteClient.stop(); quoteClient = null; quotesConnected = false;
    }
    private void paintQuotes() {
        long now = System.currentTimeMillis()/1000;
        for (Map.Entry<String, List<TextView>> entry : quoteViews.entrySet()) {
            Quote quote = quotes.get(entry.getKey());
            boolean live = !preview && quotesConnected && quote != null && FeedPolicy.freshQuote(quote.epoch, now);
            String label = quote == null ? "Quote unavailable" : String.format(Locale.US, entry.getKey().contains("JPY") ? "%.3f" : "%.5f", quote.value)
                    + (preview ? "  ·  SAMPLE" : live ? "  ·  LIVE" : "  ·  DELAYED");
            for (TextView view : entry.getValue()) { view.setText(label); view.setTextColor(live ? GREEN : MUTED); }
        }
    }
    private void paintConnection() {
        if (connection == null) return;
        connection.setText(preview ? "DESIGN PREVIEW" : fetching ? "UPDATING" : feed == null ? "NOT CONNECTED" : !lastError.isEmpty() ? "SIGNAL FEED OFFLINE" : "SIGNAL ROOM");
        connection.setTextColor(preview ? GREEN : !lastError.isEmpty() ? RED : MUTED);
        if (feedNotice == null) return;
        long now = System.currentTimeMillis()/1000;
        int fresh = 0;
        if (feed != null) for (long epoch : feed.candles.values()) if (FeedPolicy.freshCandles(epoch, now)) fresh++;
        String message;
        if (preview) message = "PREVIEW  ·  Sample cards and prices, not market signals";
        else if (!lastError.isEmpty()) message = "OFFLINE  ·  Showing the last fetched signals";
        else if (feed == null || feed.candles.isEmpty() || fresh < feed.candles.size()) message = "FEED DELAYED  ·  Some candle data is outdated";
        else message = "SIGNALS  ·  Updated " + age(feed.fetchedAt);
        feedNotice.setText(message);
        boolean current = feed != null && !feed.candles.isEmpty() && fresh == feed.candles.size() && lastError.isEmpty();
        feedNotice.setTextColor(preview || current ? GREEN : RED);
    }
    private void serverDialog() {
        EditText input = new EditText(this); input.setSingleLine(true); input.setText(server);
        input.setTextColor(TEXT); input.setHintTextColor(MUTED); input.setTextSize(14);
        input.setHint("https://signals.example.com"); input.setInputType(android.text.InputType.TYPE_CLASS_TEXT | android.text.InputType.TYPE_TEXT_VARIATION_URI);
        LinearLayout box = column(); box.setPadding(dp(22), dp(8), dp(22), dp(8)); box.addView(input);
        TextView hint = text("USB debugging: use http://127.0.0.1:8001 after running the phone-debug helper. Emulator: http://10.0.2.2:8001. Wi-Fi: your computer’s network address, port 8001.", 12, MUTED);
        hint.setPadding(0, dp(12), 0, 0); box.addView(hint);
        AlertDialog dialog = new AlertDialog.Builder(this).setTitle("Connect signal server").setView(box)
                .setNegativeButton("Cancel", null).setPositiveButton("Connect", null).create();
        dialog.setOnShowListener(ignored -> dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v -> {
            try {
                server = SignalRepository.normalizeUrl(input.getText().toString(), (getApplicationInfo().flags & ApplicationInfo.FLAG_DEBUGGABLE) != 0);
                generation++; preview = false; feed = null; lastError = ""; quotes.clear(); stopQuotes();
                prefs.edit().putString("server", server).putBoolean("preview", false).apply();
                page = "Signals"; render(); dialog.dismiss(); refresh();
            } catch (IllegalArgumentException error) { input.setError(error.getMessage()); }
        }));
        dialog.show();
    }
    private void enablePreview() {
        generation++; preview = true; stopQuotes(); prefs.edit().putBoolean("preview", true).apply();
        loadPreview(); page = "Signals"; render();
    }
    private void loadPreview() {
        feed = new SignalRepository.Feed(); feed.mode = "preview"; feed.fetchedAt = System.currentTimeMillis()/1000;
        quotes.clear();
        try {
            sample("frxEURUSD", "BUY", "OPEN", 1.08200, 1.08600, 1.08000, 1.08342, 720, null);
            sample("frxGBPUSD", "SELL", "OPEN", 1.32800, 1.32400, 1.33000, 1.32716, 1800, null);
            sample("frxGBPJPY", "SELL", "TP", 191.450, 190.850, 191.750, 190.810, 10800, 2.0);
        } catch (Exception ignored) { /* Fixed preview data only. */ }
    }
    private void sample(String symbol, String side, String status, double entry, double tp, double sl, double market, long ago, Double result) throws Exception {
        long now = System.currentTimeMillis()/1000;
        JSONObject row = new JSONObject().put("id", "preview-"+symbol).put("symbol", symbol).put("side", side)
                .put("status", status).put("entry", entry).put("tp", tp).put("sl", sl).put("rr", 2)
                .put("setup", "CHoCH").put("grade", "A").put("opened_epoch", now-ago);
        if (result != null) row.put("raw_r", result).put("closed_epoch", now-ago+3600);
        feed.signals.add(new Signal(row)); feed.candles.put(symbol, now-900); quotes.put(symbol, new Quote(market, now));
    }
    private void share(Signal s) {
        String value = (preview ? "PREVIEW / SAMPLE\n" : "Buckshots signal\n") + s.pair + " · " + s.side
                + "\nEntry: " + s.price(s.entry) + "\nTP: " + s.price(s.tp) + "\nSL: " + s.price(s.sl)
                + "\nStatus: " + FeedPolicy.status(s.status) + "\n" + time(s.opened);
        new AlertDialog.Builder(this).setTitle(s.pair).setItems(new String[]{"Copy levels", "Share signal"}, (d, choice) -> {
            if (choice == 0) {
                ((ClipboardManager) getSystemService(CLIPBOARD_SERVICE)).setPrimaryClip(ClipData.newPlainText("Signal levels", value));
                Toast.makeText(this, "Levels copied", Toast.LENGTH_SHORT).show();
            } else startActivity(Intent.createChooser(new Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT, value), "Share signal"));
        }).show();
    }
    private void registerQuote(String symbol, TextView view) { quoteViews.computeIfAbsent(symbol, key -> new ArrayList<>()).add(view); }
    private LinearLayout metric(String value, String label) {
        LinearLayout box = column(); TextView count = text(value, 25, TEXT); count.setTypeface(null, Typeface.BOLD); box.addView(count);
        summaryValues.put(label, count);
        TextView name = text(label, 9, MUTED); name.setLetterSpacing(.12f); box.addView(name); return box;
    }
    private LinearLayout level(String label, String value, int color) {
        LinearLayout box = column(); TextView name = text(label, 8, MUTED); name.setLetterSpacing(.08f); box.addView(name);
        TextView price = text(value, 15, color); price.setTypeface(Typeface.MONOSPACE, Typeface.BOLD); price.setPadding(0, dp(7), 0, 0); box.addView(price); return box;
    }
    private void empty(String title, String message) {
        add(emptyCard(title, message), 0, 0);
    }
    private LinearLayout emptyCard(String title, String message) {
        LinearLayout box = column(); box.setPadding(dp(20), dp(28), dp(20), dp(28)); box.setBackground(shape(CARD, 16, LINE));
        TextView icon = text("◎", 32, GREEN); box.addView(icon);
        TextView name = text(title, 19, TEXT); name.setTypeface(null, Typeface.BOLD); name.setPadding(0, dp(14), 0, dp(8)); box.addView(name);
        TextView body = text(message, 13, MUTED); body.setLineSpacing(dp(4), 1); box.addView(body); return box;
    }
    private TextView pill(String value, int color, int background) {
        TextView view = text(value, 10, color); view.setTypeface(null, Typeface.BOLD); view.setPadding(dp(10), dp(6), dp(10), dp(6));
        view.setBackground(shape(background, 7, 0)); return view;
    }
    private TextView action(String title, boolean primary, View.OnClickListener click) {
        TextView view = text(title, 13, primary ? BG : MUTED); view.setGravity(Gravity.CENTER); view.setMinHeight(dp(44));
        view.setTypeface(null, Typeface.BOLD); view.setPadding(dp(10), dp(8), dp(10), dp(8));
        view.setBackground(new RippleDrawable(ColorStateList.valueOf(0x3349e3ac), shape(primary ? GREEN : Color.TRANSPARENT, 10, 0), null));
        view.setOnClickListener(click); view.setFocusable(true); view.setContentDescription(title); return view;
    }
    private TextView text(String value, float size, int color) { TextView v = new TextView(this); v.setText(value); v.setTextSize(size); v.setTextColor(color); return v; }
    private LinearLayout row() { LinearLayout v = new LinearLayout(this); v.setOrientation(LinearLayout.HORIZONTAL); v.setGravity(Gravity.CENTER_VERTICAL); return v; }
    private LinearLayout column() { LinearLayout v = new LinearLayout(this); v.setOrientation(LinearLayout.VERTICAL); return v; }
    private View divider() { View v = new View(this); v.setBackgroundColor(LINE); v.setLayoutParams(new LinearLayout.LayoutParams(-1, dp(1))); return v; }
    private GradientDrawable shape(int color, int radius, int border) { GradientDrawable d = new GradientDrawable(); d.setColor(color); d.setCornerRadius(dp(radius)); if (border != 0) d.setStroke(dp(1), border); return d; }
    private void add(View view, int top, int bottom) { LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(-1, -2); p.topMargin = dp(top); p.bottomMargin = dp(bottom); content.addView(view, p); }
    private int dp(float value) { return Math.round(value * getResources().getDisplayMetrics().density); }
    private String time(long epoch) { return DisplayTime.format(epoch, ZoneId.systemDefault()); }
    private String age(long epoch) { long seconds = Math.max(0, System.currentTimeMillis()/1000-epoch); return seconds < 5 ? "just updated" : seconds < 60 ? seconds+"s ago" : seconds/60+"m ago"; }
}

import com.buckshots.signals.FeedPolicy;
import com.buckshots.signals.WebSocketFrames;
import com.buckshots.signals.DisplayTime;
import com.buckshots.signals.SignalSearch;
import java.time.ZoneId;
import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;

/** Run on a normal JDK; no Android emulator or remote data required. */
public class ClientPolicyTest {
    private static void check(boolean value, String message) { if (!value) throw new AssertionError(message); }
    private static void rejected(byte[] bytes) throws Exception {
        try { WebSocketFrames.read(new ByteArrayInputStream(bytes)); throw new AssertionError("Invalid frame accepted"); }
        catch (IOException expected) {}
    }
    public static void main(String[] args) throws Exception {
        check(SignalSearch.pair("eur/usd", "frxEURUSD"), "Pair separators and case should not matter");
        check(SignalSearch.pair(" EUR / USD ", "frxEURUSD"), "Spaced currency pairs");
        check(SignalSearch.pair("", "frxGBPJPY"), "Cleared search should show every pair");
        check(!SignalSearch.pair("EUR", "frxGBPJPY"), "Unrelated pair must be excluded");
        check(SignalSearch.signal("buy eur", "frxEURUSD", "BUY", "CHoCH", "A+", "OPEN"), "All query words should match");
        check(SignalSearch.signal("long active", "frxEURUSD", "BUY", "CHoCH", "A+", "OPEN"), "Friendly direction and status");
        check(SignalSearch.signal("A+ choch", "frxEURUSD", "BUY", "CHoCH", "A+", "OPEN"), "Grade and setup search");
        check(!SignalSearch.signal("A+", "frxEURUSD", "BUY", "CHoCH", "A", "OPEN"), "A+ must remain distinct from A");
        check(SignalSearch.signal("tp hit", "frxGBPJPY", "SELL", "CONTINUATION", "B", "TP"), "Closed outcome search");
        check(!SignalSearch.signal("buy gbp", "frxEURUSD", "BUY", "CHoCH", "A", "OPEN"), "Every search word is required");
        check(!SignalSearch.signal("sell", "frxEURUSD", "BUY", "CHoCH", "A", "OPEN"), "Direction mismatch");
        check("—".equals(DisplayTime.format(0, ZoneId.of("UTC"))), "Missing timestamp");
        check("—".equals(DisplayTime.format(Long.MAX_VALUE, ZoneId.of("UTC"))), "Invalid timestamp must not crash the UI");
        check(DisplayTime.format(1794406500L, ZoneId.of("UTC")).contains("14:15"), "Normal timestamp formatting");
        check(FeedPolicy.freshQuote(1000, 1020), "Recent tick should be fresh");
        check(!FeedPolicy.freshQuote(1000, 1031), "Old tick must be delayed");
        check(!FeedPolicy.freshQuote(1100, 1000), "Future tick must not look live");
        check(!FeedPolicy.freshQuote(0, 0), "Missing tick must not look live");
        check(FeedPolicy.freshCandles(1000, 1000+29*60), "Normal last-closed candle should be current");
        check(!FeedPolicy.freshCandles(1000, 1000+36*60), "Old candle must mark feed delayed");
        check(FeedPolicy.active("OPEN") && !FeedPolicy.active("TP"), "Closed trade must not appear active");
        check("ACTIVE".equals(FeedPolicy.status("OPEN")), "Backend status mapping");
        check("CLOSED".equals(FeedPolicy.status("unexpected")), "Unknown state must not be a new entry");
        WebSocketFrames.Frame text = WebSocketFrames.read(new ByteArrayInputStream(new byte[]{(byte)0x81,2,'o','k'}));
        check(text.fin && text.opcode == 1 && "ok".equals(new String(text.data, StandardCharsets.UTF_8)), "Read text frame");
        WebSocketFrames.Frame ping = WebSocketFrames.read(new ByteArrayInputStream(new byte[]{(byte)0x89,0}));
        check(ping.opcode == 9, "Read ping frame");
        rejected(new byte[]{(byte)0xc1,0}); // Unnegotiated compression.
        rejected(new byte[]{(byte)0x81,(byte)0x80}); // Masked server frame.
        rejected(new byte[]{(byte)0x09,0}); // Fragmented control frame.
        rejected(new byte[]{(byte)0x81,3,'a'}); // Truncated payload.
        rejected(new byte[]{(byte)0x82,0}); // Binary payload not supported by this JSON client.
        rejected(new byte[]{(byte)0x81,127,0,0,0,0,0,32,0,0}); // Larger than frame limit.
        for (int size : new int[]{0,2,125,126,1000,65536}) {
            byte[] message = new byte[size]; Arrays.fill(message, (byte)'x');
            ByteArrayOutputStream output = new ByteArrayOutputStream(); WebSocketFrames.write(output, 1, message);
            byte[] encoded = output.toByteArray(); check((encoded[1]&0x80)!=0, "Client frames must be masked");
            int header = size < 126 ? 2 : size <= 65535 ? 4 : 10;
            byte[] decoded = new byte[size];
            for (int i=0;i<size;i++) decoded[i]=(byte)(encoded[header+4+i]^encoded[header+i%4]);
            check(Arrays.equals(decoded,message), "Frame payload roundtrip");
        }
        System.out.println("PASS: search matching, timestamp formatting, quote freshness, trade states and WebSocket framing");
    }
}

package app.elakku.android;

import java.net.URI;
import java.net.URISyntaxException;
import java.util.Locale;

/**
 * Checks and tidies the address of an Elakku. Plain Java (no Android classes), so AddressTest runs on any computer.
 *
 * <p>https:// addresses are accepted. http:// only for an Elakku on this phone, your own Wi-Fi or Tailscale, which
 * is where Elakku's own "Same Wi-Fi" and "Tailscale" links (http://192.168…:8000, http://100…:8000) point.
 */
final class Address {

    enum Problem { EMPTY, NOT_AN_ADDRESS, HTTP_NOT_LOCAL }

    static final class Invalid extends Exception {
        final Problem problem;

        Invalid(Problem problem) {
            super(problem.name());
            this.problem = problem;
        }
    }

    private Address() {
    }

    /**
     * The address to save: scheme://host[:port][/path], lower-case scheme and host, without a trailing slash,
     * query or fragment. Typed without a scheme, it gets https://, or http:// for a local host.
     */
    static String clean(String typed) throws Invalid {
        String s = typed == null ? "" : typed.trim();
        if (s.isEmpty()) {
            throw new Invalid(Problem.EMPTY);
        }
        if (!s.contains("://")) {
            String host = s.split("[/:?#]", 2)[0];
            s = (isLocal(host) ? "http://" : "https://") + s;
        }
        URI uri;
        try {
            uri = new URI(s);
        } catch (URISyntaxException e) {
            throw new Invalid(Problem.NOT_AN_ADDRESS);
        }
        String scheme = uri.getScheme() == null ? "" : uri.getScheme().toLowerCase(Locale.ROOT);
        String host = uri.getHost();
        // No host, or a "name@" before it (https://your-elakku.onrender.com@somewhere.else): not an address to trust.
        if (host == null || host.isEmpty() || uri.getRawUserInfo() != null) {
            throw new Invalid(Problem.NOT_AN_ADDRESS);
        }
        host = host.toLowerCase(Locale.ROOT);
        if (scheme.equals("http")) {
            if (!isLocal(host)) {
                throw new Invalid(Problem.HTTP_NOT_LOCAL);
            }
        } else if (!scheme.equals("https")) {
            throw new Invalid(Problem.NOT_AN_ADDRESS);
        }
        String path = uri.getRawPath() == null ? "" : uri.getRawPath();
        while (path.endsWith("/")) {
            path = path.substring(0, path.length() - 1);
        }
        return scheme + "://" + host + (uri.getPort() == -1 ? "" : ":" + uri.getPort()) + path;
    }

    /**
     * This phone (localhost, 127.x), a home or office network (10.x, 192.168.x, 172.16-31.x, ….local) or Tailscale
     * (100.64-127.x).
     */
    static boolean isLocal(String host) {
        String h = host.toLowerCase(Locale.ROOT);
        if (h.endsWith(".")) {
            h = h.substring(0, h.length() - 1);
        }
        if (h.equals("localhost") || (h.endsWith(".local") && h.length() > ".local".length())) {
            return true;
        }
        int[] ip = ipv4(h);
        if (ip == null) {
            return false;
        }
        return ip[0] == 127 || ip[0] == 10
                || (ip[0] == 192 && ip[1] == 168)
                || (ip[0] == 172 && ip[1] >= 16 && ip[1] <= 31)
                || (ip[0] == 100 && ip[1] >= 64 && ip[1] <= 127);
    }

    /** The four numbers of a dotted IPv4 address, or null for anything else (names are never looked up). */
    private static int[] ipv4(String h) {
        String[] parts = h.split("\\.", -1);
        if (parts.length != 4) {
            return null;
        }
        int[] out = new int[4];
        for (int i = 0; i < 4; i++) {
            String p = parts[i];
            if (p.isEmpty() || p.length() > 3) {
                return null;
            }
            for (int j = 0; j < p.length(); j++) {
                if (p.charAt(j) < '0' || p.charAt(j) > '9') {
                    return null;
                }
            }
            out[i] = Integer.parseInt(p);
            if (out[i] > 255) {
                return null;
            }
        }
        return out;
    }
}

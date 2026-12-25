package app.elakku.android;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;
import static org.junit.Assert.fail;

import org.junit.Test;

public class AddressTest {

    private static void accepted(String typed, String saved) throws Address.Invalid {
        assertEquals(saved, Address.clean(typed));
    }

    private static void refused(String typed, Address.Problem problem) {
        try {
            Address.clean(typed);
            fail("accepted " + typed);
        } catch (Address.Invalid e) {
            assertEquals(typed, problem, e.problem);
        }
    }

    @Test
    public void httpsAddressesAreTidied() throws Address.Invalid {
        accepted("https://your-elakku.onrender.com", "https://your-elakku.onrender.com");
        accepted("  https://your-elakku.onrender.com///  ", "https://your-elakku.onrender.com");
        accepted("HTTPS://Your-Elakku.OnRender.com/", "https://your-elakku.onrender.com");
        accepted("https://example.trycloudflare.com/?x=1#top", "https://example.trycloudflare.com");
        accepted("https://example.org:8443/elakku/", "https://example.org:8443/elakku");
        accepted("your-elakku.onrender.com", "https://your-elakku.onrender.com");
    }

    @Test
    public void httpOnlyForThisPhoneWifiAndTailscale() throws Address.Invalid {
        accepted("http://127.0.0.1:8000", "http://127.0.0.1:8000");
        accepted("http://192.168.1.20:8000/", "http://192.168.1.20:8000");
        accepted("http://10.0.0.5:8000", "http://10.0.0.5:8000");
        accepted("http://172.16.0.9:8000", "http://172.16.0.9:8000");
        accepted("http://172.31.255.1:8000", "http://172.31.255.1:8000");
        accepted("http://100.101.102.103:8000", "http://100.101.102.103:8000");
        accepted("http://localhost:8000", "http://localhost:8000");
        accepted("http://my-laptop.local:8000", "http://my-laptop.local:8000");
        accepted("192.168.1.20:8000", "http://192.168.1.20:8000");

        refused("http://your-elakku.onrender.com", Address.Problem.HTTP_NOT_LOCAL);
        refused("http://172.32.0.1:8000", Address.Problem.HTTP_NOT_LOCAL);
        refused("http://192.169.1.1", Address.Problem.HTTP_NOT_LOCAL);
        refused("http://100.128.0.1", Address.Problem.HTTP_NOT_LOCAL);
        refused("http://8.8.8.8", Address.Problem.HTTP_NOT_LOCAL);
        refused("http://127.0.0.1.example.com", Address.Problem.HTTP_NOT_LOCAL);
        refused("http://local", Address.Problem.HTTP_NOT_LOCAL);
        refused("http://999.168.1.1", Address.Problem.NOT_AN_ADDRESS);  // not a valid IP address or name
    }

    @Test
    public void notAddresses() {
        refused("", Address.Problem.EMPTY);
        refused("   ", Address.Problem.EMPTY);
        refused(null, Address.Problem.EMPTY);
        refused("javascript:alert(1)", Address.Problem.NOT_AN_ADDRESS);
        refused("file:///sdcard/x.html", Address.Problem.NOT_AN_ADDRESS);
        refused("ftp://example.org", Address.Problem.NOT_AN_ADDRESS);
        refused("intent://open#Intent;end", Address.Problem.NOT_AN_ADDRESS);
        refused("https://", Address.Problem.NOT_AN_ADDRESS);
        refused("https://two words.com", Address.Problem.NOT_AN_ADDRESS);
        refused("https://your-elakku.onrender.com@example.org", Address.Problem.NOT_AN_ADDRESS);
    }

    @Test
    public void localHosts() {
        assertTrue(Address.isLocal("127.0.0.1"));
        assertTrue(Address.isLocal("LOCALHOST"));
        assertTrue(Address.isLocal("phone.local."));
        assertFalse(Address.isLocal("192.168.1"));
        assertFalse(Address.isLocal("192.168.1.1.1"));
        assertFalse(Address.isLocal("192.168.01x.1"));
        assertFalse(Address.isLocal("example.com"));
    }
}

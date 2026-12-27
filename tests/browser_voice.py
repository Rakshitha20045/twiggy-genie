"""Exercise browser voice wiring with a controlled Web Speech API fixture."""
import json
import os
from playwright.sync_api import expect, sync_playwright

BASE = os.getenv("TWIGGY_URL", "http://127.0.0.1:8779")
FIXTURE = """
window.spoken = [];
Object.defineProperty(window, 'speechSynthesis', {value: {
  speak(utterance) { window.spoken.push(utterance.text); }, cancel() {}
}});
window.SpeechSynthesisUtterance = class { constructor(text) { this.text = text; } };
window.SpeechRecognition = class {
  constructor() { window.mic = this; }
  start() { if (window.failStart) throw new Error('start failed'); }
  stop() { this.onend(); }
};
"""


def main():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="msedge", headless=True, args=["--use-fake-device-for-media-stream"])
        page = browser.new_page()
        api = page.request
        token = api.post(BASE + "/api/eval/token", data={"city":"Hyderabad","diet":"veg","budget":400}).json()["token"]
        headers = {"Authorization":"Bearer " + token}
        def seed(page, script):
            page.add_init_script(script + "\nsessionStorage.setItem('twiggyToken'," + json.dumps(token) + ");")
            page.goto(BASE)
            expect(page.locator("#workspace")).to_be_visible()
        seed(page, FIXTURE)
        mic = page.locator("#voice")
        status = page.locator("#voice-status")
        send = page.locator("#send")

        def transcript(text):
            mic.click()
            page.evaluate("""text => { mic.onresult({resultIndex:0,results:[[{transcript:text}]]}); mic.onend(); }""", text)

        mic.click()
        page.evaluate("mic.onerror({error:'not-allowed'}); mic.onend()")
        expect(status).to_contain_text("permission was denied")
        mic.click()
        page.evaluate("mic.onerror({error:'network'}); mic.onend()")
        expect(status).to_contain_text("recognition failed")
        mic.click()
        page.evaluate("mic.onerror({error:'no-speech'}); mic.onend()")
        expect(status).to_contain_text("No speech was detected")
        page.evaluate("window.failStart=true")
        mic.click()
        expect(status).to_contain_text("Could not start")
        page.evaluate("window.failStart=false")
        transcript("   ")
        expect(status).to_contain_text("No speech")
        expect(page.locator("#message")).to_have_value("")
        assert not api.get(BASE + "/api/cart",headers=headers).json()["items"]

        request = "Order 10 Rava Upma (menu ID D1429)"
        transcript(request)
        expect(page.locator("#message")).to_have_value(request)
        assert not api.get(BASE + "/api/cart",headers=headers).json()["items"]
        send.click()
        expect(page.locator("#messages")).to_contain_text("above your")
        assert not api.get(BASE + "/api/orders",headers=headers).json()
        assert page.evaluate("spoken.some(t => t.includes('above your'))")

        assert api.post(BASE+"/api/cart/budget",headers=headers,data={"amount":5000,"confirm":True}).ok
        transcript(request + ", gluten free")
        send.click()
        expect(page.locator("#messages")).to_contain_text("No open restaurant")
        assert not api.get(BASE + "/api/cart",headers=headers).json()["items"]
        assert api.post(BASE+"/api/cart/reset",headers=headers,data={}).ok
        assert api.post(BASE+"/api/cart/budget",headers=headers,data={"amount":5000,"confirm":True}).ok
        transcript(request)
        send.click()
        expect(page.locator("#checkout")).to_contain_text("Rava Upma")
        assert page.evaluate("spoken.some(t => t.includes('Rava Upma') && t.includes('Total'))")

        transcript("no")
        assert not api.get(BASE+"/api/orders",headers=headers).json()
        send.click()
        expect(page.locator("#messages")).to_contain_text("Order declined")
        page.get_by_role("button",name="Review order").click()
        transcript("yes")
        assert not api.get(BASE+"/api/orders",headers=headers).json()
        send.click()
        expect(page.locator("#messages")).to_contain_text("Please confirm again")
        assert not api.get(BASE+"/api/orders",headers=headers).json()
        assert page.evaluate("spoken.some(t => t.includes('confirm again'))")
        transcript("yes")
        send.click()
        expect(page.locator("#messages")).to_contain_text("placed.")
        assert len(api.get(BASE+"/api/orders",headers=headers).json()) == 1
        assert page.evaluate("spoken.some(t => t.includes('placed'))")

        unsupported = browser.new_page()
        seed(unsupported, "window.SpeechRecognition=undefined; window.webkitSpeechRecognition=undefined;")
        expect(unsupported.locator("#voice")).to_be_hidden()
        expect(unsupported.locator("#voice-status")).to_contain_text("unavailable")
        expect(unsupported.locator("#message")).to_be_editable()

        # A native browser permission check on the same local origin.
        native = browser.new_page()
        cdp = native.context.new_cdp_session(native)
        cdp.send("Browser.setPermission", {"permission":{"name":"microphone"},"setting":"denied","origin":BASE})
        native.goto(BASE)
        assert native.evaluate("""async () => {
          try { const stream = await navigator.mediaDevices.getUserMedia({audio:true});
                stream.getTracks().forEach(track=>track.stop()); return false; }
          catch (error) { return error.name === 'NotAllowedError'; }
        }""")
        allowed_context = browser.new_context()
        allowed_context.grant_permissions(["microphone"], origin=BASE)
        allowed = allowed_context.new_page()
        allowed.goto(BASE)
        assert allowed.evaluate("""async () => {
          const stream = await navigator.mediaDevices.getUserMedia({audio:true});
          const available = stream.getAudioTracks().length === 1;
          stream.getTracks().forEach(track=>track.stop());
          return available;
        }""")
        browser.close()
    print("Edge voice fixture: recognition, transcript review, empty, errors, unsupported, budget/allergen blocks, decline, two approvals and speech output passed. Native denied and granted microphone permission with a virtual capture device passed.")


if __name__ == "__main__":
    main()

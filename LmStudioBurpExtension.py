# LmStudioBurpExtension.py
#
# Burp Suite extension (Python / Jython)
# Adds a context-menu item "Send to LM Studio" that sends the selected
# HTTP request + response to an LM Studio OpenAI-compatible endpoint
# and shows the model's analysis.

from burp import IBurpExtender, IContextMenuFactory, IContextMenuInvocation

from javax.swing import JMenuItem, JOptionPane, JScrollPane, JTextArea, JFrame
from java.awt import BorderLayout

from java.net import URL
from java.io import OutputStreamWriter, BufferedReader, InputStreamReader

import json


class BurpExtender(IBurpExtender, IContextMenuFactory):

    # === CONFIGURE THESE FOR YOUR LM STUDIO INSTANCE ===
    API_URL = "http://localhost:1234/v1/chat/completions"
    MODEL   = "qwen2.5-coder-14b"   # e.g. "qwen2.5-coder-32b-instruct"

    def registerExtenderCallbacks(self, callbacks):
        """
        Called by Burp when the extension is loaded.
        """
        self._callbacks = callbacks
        self._helpers = callbacks.getHelpers()

        callbacks.setExtensionName("LM Studio Assistant (Python)")
        callbacks.printOutput("LM Studio Assistant (Python) loaded.")

        # Register this class as a context menu factory
        callbacks.registerContextMenuFactory(self)

    # IContextMenuFactory -----------------------------------------------------

    def createMenuItems(self, invocation):
        """
        Called by Burp when the user right-clicks somewhere that can show HTTP messages.
        We add our "Send to LM Studio" item when appropriate.
        """
        messages = invocation.getSelectedMessages()
        if not messages:
            return None

        context = invocation.getInvocationContext()
        allowed_contexts = [
            IContextMenuInvocation.CONTEXT_MESSAGE_EDITOR_REQUEST,
            IContextMenuInvocation.CONTEXT_MESSAGE_EDITOR_RESPONSE,
            IContextMenuInvocation.CONTEXT_MESSAGE_VIEWER_REQUEST,
            IContextMenuInvocation.CONTEXT_MESSAGE_VIEWER_RESPONSE,
            IContextMenuInvocation.CONTEXT_PROXY_HISTORY,
            IContextMenuInvocation.CONTEXT_TARGET_SITE_MAP_TABLE,
        ]

        if context not in allowed_contexts:
            return None

        http_message = messages[0]  # just take the first selected item

        menu_item = JMenuItem("Send to LM Studio",
                              actionPerformed=lambda evt, m=http_message: self._send_to_lmstudio(m))

        return [menu_item]

    # Core logic --------------------------------------------------------------

    def _send_to_lmstudio(self, message):
        """
        Extract request/response, build prompt, call LM Studio, show result.
        """
        try:
            request_bytes = message.getRequest()
            if request_bytes is not None:
                request_str = self._helpers.bytesToString(request_bytes)
            else:
                request_str = "(no request captured)"

            response_bytes = message.getResponse()
            if response_bytes is not None:
                response_str = self._helpers.bytesToString(response_bytes)
            else:
                response_str = "(no response captured)"

            prompt = self._build_prompt(request_str, response_str)
            result_text = self._call_lmstudio(prompt)

            self._show_result_window(result_text)

        except Exception as e:
            self._callbacks.printError("Error in _send_to_lmstudio: %s" % e)
            JOptionPane.showMessageDialog(
                None,
                "Error sending to LM Studio:\n%s" % e,
                "LM Studio Error",
                JOptionPane.ERROR_MESSAGE
            )

    def _build_prompt(self, request_str, response_str):
        """
        Build the prompt that will be sent to the model.
        Adjust this to match how you want the analysis.
        """
        lines = [
            "You are a penetration testing assistant running inside Burp Suite.",
            "Analyze the following HTTP request and (if present) its response.",
            "Identify any security issues, discuss impact, and propose follow-up tests.",
            "",
            "=== HTTP REQUEST ===",
            request_str,
            "",
            "=== HTTP RESPONSE ===",
            response_str,
            "",
            "Return a concise, bullet-point style analysis suitable for a bug bounty report."
        ]
        return "\n".join(lines)

    def _call_lmstudio(self, prompt):
        """
        Make an HTTP POST to LM Studio's OpenAI-compatible endpoint.
        Tries to parse choices[0].message.content, falls back to raw JSON.
        """
        # Build JSON body
        payload = {
            "model": self.MODEL,
            "messages": [
                {"role": "user", "content": prompt}
            ],
            "temperature": 0.0
        }

        body = json.dumps(payload)

        # Use Java's HttpURLConnection through java.net.URL
        url = URL(self.API_URL)
        conn = url.openConnection()
        conn.setDoOutput(True)
        conn.setRequestMethod("POST")
        conn.setRequestProperty("Content-Type", "application/json")

        # Send the request body
        out = OutputStreamWriter(conn.getOutputStream(), "UTF-8")
        out.write(body)
        out.flush()
        out.close()

        status_code = conn.getResponseCode()

        # Read response (errorStream if non-2xx)
        if status_code / 100 == 2:
            stream = conn.getInputStream()
        else:
            stream = conn.getErrorStream()

        reader = BufferedReader(InputStreamReader(stream, "UTF-8"))
        lines = []
        line = reader.readLine()
        while line is not None:
            lines.append(line)
            line = reader.readLine()
        reader.close()

        resp_body = "\n".join(lines)

        # Try to extract choices[0].message.content
        try:
            data = json.loads(resp_body)
            choices = data.get("choices")
            if choices:
                msg = choices[0].get("message", {})
                content = msg.get("content")
                if content:
                    return content.strip()
        except Exception as e:
            self._callbacks.printOutput("Failed to parse JSON response: %s" % e)

        # Fallback: show raw JSON
        return "Raw response from LM Studio (status %d):\n\n%s" % (status_code, resp_body)

    def _show_result_window(self, text):
        """
        Simple Swing window to display the model's answer.
        """
        frame = JFrame("LM Studio Result")
        frame.setDefaultCloseOperation(JFrame.DISPOSE_ON_CLOSE)

        text_area = JTextArea(text, 30, 100)
        text_area.setEditable(False)
        scroll = JScrollPane(text_area)

        frame.getContentPane().setLayout(BorderLayout())
        frame.getContentPane().add(scroll, BorderLayout.CENTER)

        frame.pack()
        frame.setLocationRelativeTo(None)
        frame.setVisible(True)

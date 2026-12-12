"""The model should return the requested object directly, not escape it into a JSON string."""
import json
import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from videostudio import cdp_daemon
from videostudio.cdp_page import composer_expression, send_button_expression, snapshot_expression


class ObjectEnvelopeTests(unittest.IsolatedAsyncioTestCase):
    async def send(self, draft='', high_error=None):
        identifier = 'request-identity'; marker = '[VideoStudio request request-identity]'
        prompt = 'Return scenes with an English prompt containing quotes and apostrophes.'
        bridge = cdp_daemon.ChromeChatGPTBridge.__new__(cdp_daemon.ChromeChatGPTBridge)
        bridge.note = MagicMock(); bridge.journal = MagicMock(); bridge.ensure_high_effort = AsyncMock(side_effect=high_error)
        bridge._close_menu = AsyncMock()
        bridge.page_ready = AsyncMock(return_value=('target', 'session', {'draft': draft}))
        typed = [draft]; inserted = []
        async def command(method, params=None, **kwargs):
            if method == 'Input.insertText':
                typed[0] = params['text']; inserted.append(params['text'])
            return {}
        async def evaluate(session, expression):
            if expression in (composer_expression(), send_button_expression()):return {'x': 10, 'y': 20}
            if expression == snapshot_expression(marker):
                return {'draft': typed[0], 'mode': 'chat', 'login': False, 'challenge': False, 'generating': False}
            return None
        bridge.cdp = SimpleNamespace(command=AsyncMock(side_effect=command))
        bridge.evaluate = AsyncMock(side_effect=evaluate)
        await bridge._send_prompt('video-job', identifier, marker, prompt, [])
        return typed[0], inserted, bridge

    async def test_a_new_request_asks_for_a_result_object_without_stringification(self):
        wrapped, inserted, bridge = await self.send()
        self.assertEqual(len(inserted), 1)
        self.assertIn('"result": {}', wrapped)
        self.assertIn('result must be an object', wrapped.lower())
        self.assertNotIn('"your_response":', wrapped)
        self.assertIn('[VideoStudio request request-identity]', wrapped)
        bridge.journal.claim_send.assert_called_once_with('request-identity')
        bridge.ensure_high_effort.assert_awaited_once_with('session', control_wait=1.0)

    async def test_high_controls_are_not_a_send_requirement(self):
        # The owner's selected effort is preserved; the existing final Chat guard still protects Send.
        wrapped, inserted, bridge = await self.send(high_error=TimeoutError('No High control within one second'))
        self.assertEqual(len(inserted), 1)
        bridge.ensure_high_effort.assert_awaited_once_with('session', control_wait=1.0)

    async def test_the_real_control_probe_is_bounded_to_one_second(self):
        bridge = cdp_daemon.ChromeChatGPTBridge.__new__(cdp_daemon.ChromeChatGPTBridge)
        bridge.evaluate = AsyncMock(return_value={'high': False, 'button': None, 'slider': None})
        bridge._close_menu = AsyncMock()
        bridge.cdp = SimpleNamespace(command=AsyncMock())
        with self.assertRaises((TimeoutError, RuntimeError)):
            await asyncio.wait_for(bridge.ensure_high_effort('session', control_wait=1.0), timeout=1.25)
        self.assertEqual(bridge.cdp.command.await_count, 0)

    async def test_an_exact_legacy_prepared_draft_is_preserved_verbatim(self):
        old = ('[VideoStudio request request-identity]\n'
               'Return scenes with an English prompt containing quotes and apostrophes.\n'
               'Return exactly one JSON object with this envelope: '
               + json.dumps({'request_id': 'request-identity', 'result': {'your_response': 'replace with the requested JSON object'}}, ensure_ascii=False)
               + cdp_daemon.REPLY_AS_TEXT)
        wrapped, inserted, bridge = await self.send(old)
        self.assertEqual(wrapped, old)
        self.assertEqual(inserted, [])
        bridge.journal.claim_send.assert_called_once_with('request-identity')


if __name__ == '__main__':
    unittest.main()

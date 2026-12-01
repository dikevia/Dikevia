"""Native Android identity isolation and stale-callback regression contracts.

The Gradle CI compiles these same Kotlin files; these assertions additionally
protect the high-risk sign-out and cross-organization state boundaries.
"""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
ANDROID = ROOT / "android/app/src/main/java/fr/dikevia/commercial"
ACTIVITY = ANDROID / "NativePreviewActivity.kt"
SCREEN = ANDROID / "feature/home/NativeHomeScreen.kt"


def test_signout_clears_credentials_and_sensitive_memory_immediately():
    activity = ACTIVITY.read_text(encoding="utf-8")
    signout = activity.split("                onSignOut = {", 1)[1].split(
        "                onSendQuestion =", 1
    )[0]
    assert "auth.clearLocalSession()" in signout
    assert "clearPrivateNativeState()" in signout
    # Logout can fail in the external Auth0 browser; the local session is
    # already cleared before we start that flow.
    assert signout.index("clearPrivateNativeState()") < signout.index("auth.logout(")
    private_clear = activity.split(
        "    private fun clearPrivateNativeState() {", 1
    )[1].split("    private fun resetConversationForContextChange()", 1)[0]
    for state in (
        "credentials = null",
        "authenticated = false",
        "organizations = emptyList()",
        "selectedOrganizationId = null",
        "savedSessions = emptyList()",
        "chatHistory = emptyList()",
        "instancePreparation = \"\"",
        "confirmLocalDocumentAiTransfer = false",
        "pendingPdfText = null",
        "pendingZipAttachments = emptyList()",
        "conversationId = null",
        "conversationEpoch += 1",
        "chatTranscript.clear()",
        "sending = false",
        "textToSpeech?.stop()",
    ):
        assert state in private_clear, state


def test_pending_conversation_restore_cannot_replace_newer_chat():
    activity = ACTIVITY.read_text(encoding="utf-8")
    restore = activity.split("    private fun openChatHistory(", 1)[1].split(
        "    private fun deleteChatHistory(", 1
    )[0]
    assert "val restoreEpoch = ++conversationEpoch" in restore
    assert restore.count("conversationEpoch != restoreEpoch") == 2
    assert restore.count("credentials?.accessToken != session.accessToken") == 2
    assert "conversationId = item.id" in restore
    assert "sending = false" in restore


def test_pending_turns_do_not_overwrite_newer_state_or_account():
    activity = ACTIVITY.read_text(encoding="utf-8")
    ask = activity.split("    private fun sendQuestion(", 1)[1].split(
        "    private fun readAloud(", 1
    )[0]
    assert ask.count("conversationEpoch == conversationEpochAtSend") >= 4
    assert ask.count("credentials?.accessToken == session.accessToken") >= 4
    assert "credentials?.accessToken != session.accessToken" in ask
    assert ask.index("credentials?.accessToken != session.accessToken") < ask.index(
        "conversationId = answer.conversationId"
    )
    assert ask.index("credentials?.accessToken != session.accessToken") < ask.index(
        "sending = false\n                    conversationId"
    )


def test_local_attachment_bytes_are_scoped_to_account_and_organization():
    screen = SCREEN.read_text(encoding="utf-8")
    for state in (
        "question",
        "attachments",
        "attachmentError",
        "voiceMode",
        "pendingPhotoUri",
        "lastAutoSpoken",
        "selectedInstance",
        "instanceObjet",
        "instanceAgenda",
        "sessionTitle",
        "sessionDate",
        "sessionMinutes",
        "openedSession",
        "instancePanelOpen",
        "contextPanelOpen",
        "conversationToDelete",
    ):
        assert f"var {state} by remember(authenticated, selectedOrganizationId)" in screen
    assert "selectedOrganizationId != organizationAtSelection" in screen
    assert "selectedOrganizationId != organizationAtCapture" in screen
    assert "onConfirmLocalDocumentAiTransferChange(false)" in screen


def test_history_and_session_loads_reject_old_identity():
    activity = ACTIVITY.read_text(encoding="utf-8")
    assert "historyLoadGeneration == loadGeneration" in activity
    assert "sessionLoadGeneration == loadGeneration" in activity
    assert activity.count("credentials?.accessToken == session.accessToken") >= 8
    assert "chatHistory = emptyList()" in activity

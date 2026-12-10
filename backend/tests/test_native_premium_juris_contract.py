"""Native UI regression contracts for the premium, source-grounded Juris experience.

These assertions complement the real Android Gradle build; they never replace
physical-device Auth0 acceptance testing.
"""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
NATIVE = (
    ROOT / "android/app/src/main/java/fr/dikevia/commercial"
    / "feature/home/NativeHomeScreen.kt"
)
PREMIUM = (
    ROOT / "android/app/src/main/java/fr/dikevia/commercial"
    / "feature/home/PremiumJurisUi.kt"
)
ORB = (
    ROOT / "android/app/src/main/java/fr/dikevia/commercial"
    / "designsystem/JurisOrb.kt"
)


def test_native_dark_chat_and_drawer_do_not_replace_the_real_orb():
    home = NATIVE.read_text(encoding="utf-8")
    premium = PREMIUM.read_text(encoding="utf-8")
    orb = ORB.read_text(encoding="utf-8")

    assert "PremiumJurisDrawer(" in home
    assert "PremiumJurisConversation(" in home
    assert "JurisVisuals.Background" in home
    assert "InteractiveJurisOrb(state = state, diameter = diameter, onDoubleTap = onOpenModules)" in premium
    assert "JurisOrbState.SEARCHING" in orb
    assert "RuntimeShader(ORB_AGSL)" in orb
    assert "if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU)" in orb


def test_new_drawer_uses_existing_chat_and_instances_workflows():
    home = NATIVE.read_text(encoding="utf-8")
    premium = PREMIUM.read_text(encoding="utf-8")
    assert "onRefreshHistory = onRefreshChatHistory" in home
    assert "onOpenChatHistory(conversation)" in home
    assert "onDeleteConversation = { conversationToDelete = it }" in home
    assert "onInstance = { code ->" in home
    assert "instancePanelOpen = true" in home
    assert "onDefense = {" in home
    assert "onNewChat()" in home
    assert "Défense individuelle" in premium
    # The guided defense entry uses the same Juris conversation, not an unsourced AI route.
    assert "question = \"Je souhaite préparer la défense" in home


def test_native_composer_handles_files_with_explicit_ai_consent():
    home = NATIVE.read_text(encoding="utf-8")
    assert "value.isNotEmpty() || attachments.isNotEmpty()" in home
    assert "(attachments.isEmpty() || confirmLocalDocumentAiTransfer)" in home
    assert "onConfirmLocalDocumentAiTransferChange" in home
    assert "attachments.size < 8" in home
    assert "onCreateZip(attachments.toList())" in home
    assert "onSendQuestion(" in home
    assert "onSendQuestion(buildJurisInstancePrompt" in home
    assert "attachmentError.isNotBlank()" in home
    assert "Format non pris en charge" in home
    assert "Photo trop volumineuse (20 Mo maximum)." in home
    assert "Limite de 8 pièces ou 60 Mo au total atteinte" in home


def test_native_dark_system_bars_and_beta_launcher():
    activity = (
        ROOT / "android/app/src/main/java/fr/dikevia/commercial/NativePreviewActivity.kt"
    ).read_text(encoding="utf-8")
    gradle = (ROOT / "android/app/build.gradle.kts").read_text(encoding="utf-8")
    assert "isAppearanceLightStatusBars = false" in activity
    assert "isAppearanceLightNavigationBars = false" in activity
    assert 'buildConfigField("boolean", "ENABLE_NATIVE_PREVIEW", "true")' in gradle


def test_radial_workspace_preserves_existing_navigation_and_explicit_submission():
    home = NATIVE.read_text(encoding="utf-8")
    premium = PREMIUM.read_text(encoding="utf-8")
    orb = ORB.read_text(encoding="utf-8")
    menu = (PREMIUM.parent / "JurisWorkspaceMenu.kt").read_text(encoding="utf-8")
    assert "onDoubleTap = doubleTap" in orb
    assert "detectDragGestures(" in orb
    assert "onDoubleTap = onDismiss" in menu
    assert "TextButton(onClick = onOpenModules)" in premium
    assert "Text(\"Modules\"" in home
    assert "PremiumJurisDrawer(" in home
    assert "maxWidth >= 290.dp" in menu
    handler = home.split("if (workspaceMenuOpen && !administrationEdition)", 1)[1].split(
        "if (workspaceInstancePickerOpen", 1
    )[0]
    assert "authenticated && selectedOrganizationId != null && !sending" in handler
    assert "WorkspaceAction.INSTANCES -> workspaceInstancePickerOpen = true" in handler
    assert "filePicker.launch" in handler
    assert "onSendQuestion(" not in handler
    assert "onNewChat(" not in handler
    assert "onConfirmLocalDocumentAiTransferChange(" not in handler
    assert "attachments = emptyList()" not in handler
    assert "WorkspaceAction.SOURCES -> libraryWorkspaceOpen = true" in handler
    assert "question.isBlank()" in handler


def test_radial_dossiers_use_authenticated_existing_routes_without_automatic_creation():
    home = NATIVE.read_text(encoding="utf-8")
    workspace = (PREMIUM.parent / "DossierWorkspace.kt").read_text(encoding="utf-8")
    api = (ROOT / "android/app/src/main/java/fr/dikevia/commercial/core/api/DikeviaApiClient.kt").read_text(encoding="utf-8")
    activity = (ROOT / "android/app/src/main/java/fr/dikevia/commercial/NativePreviewActivity.kt").read_text(encoding="utf-8")
    assert "WorkspaceAction.DOSSIERS -> dossierWorkspaceOpen = true" in home
    assert "key(selectedOrganizationId)" in home
    assert "load(conversation, false)" in workspace
    assert "load(item, true)" in workspace
    assert "Constituer le dossier" in workspace
    assert "onSendQuestion(" not in workspace
    assert "onNewChat(" not in workspace
    assert "throw cancel" in workspace
    assert "if (create) \"POST\" else \"GET\"" in api
    assert "if (!create && error.statusCode == 404) return null" in api
    assert "onLoadDossier = ::loadLegalDossier" in activity
    assert "api.loadLegalDossier(session.accessToken, session.idToken, organizationId, id, create)" in activity


def test_native_dossier_editor_and_pdf_keep_the_persisted_evidence_and_revision():
    home = NATIVE.read_text(encoding="utf-8")
    workspace = (PREMIUM.parent / "DossierWorkspace.kt").read_text(encoding="utf-8")
    api = (ROOT / "android/app/src/main/java/fr/dikevia/commercial/core/api/DikeviaApiClient.kt").read_text(encoding="utf-8")
    activity = (ROOT / "android/app/src/main/java/fr/dikevia/commercial/NativePreviewActivity.kt").read_text(encoding="utf-8")
    assert "onSaveDossier = onSaveDossier" in home
    assert "onSaveDossier = ::saveLegalDossier" in activity
    assert "dossier = onSaveDossier(current, changes)" in workspace
    assert "drafts.filter" in workspace
    assert "enabled = !exporting && !loading && !editing && !saving" in workspace
    assert "if (!exporting && !editing && !saving) onDismiss()" in workspace
    editor = api.split("fun updateLegalDossier(", 1)[1].split("fun downloadLegalDossierPdf(", 1)[0]
    assert '.put("expected_updated_at", dossier.updatedAt)' in editor
    assert 'fields.keys.all { it in allowed }' in editor
    assert '"documents_and_evidence"' not in editor
    assert '"legal_analyses"' not in editor
    assert '"legal_sources"' not in editor
    assert '"VALIDE_HUMAINEMENT"' not in editor
    assert 'ActivityResultContracts.CreateDocument("application/pdf")' in workspace
    assert 'if (uri != null && id != null)' in workspace
    assert 'val bytes = onDownloadDossierPdf(id)' in workspace
    assert 'context.contentResolver.openOutputStream(uri, "wt")' in workspace
    assert 'exportTarget = current.conversationId' in workspace
    pdf = api.split("fun downloadLegalDossierPdf(", 1)[1].split("fun getChatMessages(", 1)[0]
    assert '/api/v1/chat/conversations/$safeId/dossier/pdf' in pdf
    assert 'connection.useCaches = false' in pdf
    assert 'X-Organization-ID' in pdf
    assert '%PDF-' in pdf and 'output.size() + count <= maxBytes' in pdf


def test_native_drafting_workspace_prepares_bounded_requests_without_submitting_or_overwriting():
    home = NATIVE.read_text(encoding="utf-8")
    drafting = (PREMIUM.parent / "DraftingWorkspace.kt").read_text(encoding="utf-8")
    assert "WorkspaceAction.DRAFTING -> draftingWorkspaceOpen = true" in home
    assert "canInsert = question.isBlank() && !sending" in home
    assert "if (authenticated && selectedOrganizationId != null && !sending && question.isBlank())" in home
    assert "question = request" in home
    assert "onSendQuestion(" not in drafting
    assert "onNewChat(" not in drafting
    assert "require(it.length <= 5000)" in drafting
    assert "require(facts.isNotBlank() && objective.isNotBlank())" in drafting
    assert "N'invente aucun fait" in drafting
    assert "Ne présume pas la recevabilité" in drafting
    assert "pas encore envoyée" in drafting
    for template in ("RECOURS_GRACIEUX", "PROTECTION", "ENTRETIEN", "PIECES", "DISCIPLINE", "CST", "F3SCT"):
        assert template + "(" in drafting


def test_native_library_uses_dated_authenticated_search_and_explicit_followup():
    home = NATIVE.read_text(encoding="utf-8")
    library = (PREMIUM.parent / "LegalLibraryWorkspace.kt").read_text(encoding="utf-8")
    api = (ROOT / "android/app/src/main/java/fr/dikevia/commercial/core/api/DikeviaApiClient.kt").read_text(encoding="utf-8")
    activity = (ROOT / "android/app/src/main/java/fr/dikevia/commercial/NativePreviewActivity.kt").read_text(encoding="utf-8")
    assert "WorkspaceAction.SOURCES -> libraryWorkspaceOpen = true" in home
    assert "onSearchLibrary = ::searchLegalLibrary" in activity
    assert "api.searchLegalLibrary(session.accessToken, session.idToken, organizationId" in activity
    assert '"/api/v1/legal/knowledge/search"' in api
    assert '"/api/v1/legal/jurisprudence/administrative/search"' in api
    assert 'java.net.URLEncoder.encode(query.trim(), "UTF-8")' in api
    assert 'require(isLegalLibraryDate(it))' in api
    assert 'isLenient = false' in api
    assert "onSearch(query.trim(), searchDate, caseLaw)" in library
    assert 'response.optString("warning")' in library
    assert "Métadonnées et extrait éventuel" in library
    assert "Ne présume pas son applicabilité" in library
    assert "onSendQuestion(" not in library
    assert "onNewChat(" not in library


def test_native_dossier_retry_preserves_original_operation_and_export_cancel():
    workspace = (PREMIUM.parent / "DossierWorkspace.kt").read_text(encoding="utf-8")
    assert "lastLoadWasCreation = create" in workspace
    assert "load(conversation, false)" in workspace
    assert "load(item, true)" in workspace
    assert "load(item, lastLoadWasCreation)" in workspace
    assert 'if (id != null) exportStatus = "Export annulé."' in workspace
    assert "exportTarget = null" in workspace


def test_double_tap_workspace_exposes_four_direct_instance_routes():
    home = NATIVE.read_text(encoding="utf-8")
    menu = (PREMIUM.parent / "JurisWorkspaceMenu.kt").read_text(encoding="utf-8")
    assert 'listOf("CST" to "▤", "CAP" to "▦", "CCP" to "▧", "F3SCT" to "✚")' in menu
    assert "instanceActions.forEachIndexed" in menu
    assert "instanceActions.chunked(2)" in menu
    assert menu.count("{ onSelectInstance(code) }") == 2
    assert "WorkspaceAction.entries.filter { it != WorkspaceAction.INSTANCES }" in menu
    handler = home.split("onSelectInstance = { code ->", 1)[1].split("onSelect = { action ->", 1)[0]
    assert "authenticated && selectedOrganizationId != null && !sending" in handler
    assert "instances.any { it.acronym == code }" in handler
    assert "if (selectedInstance != code)" in handler
    assert "workspaceMenuOpen = false" in handler
    assert "instancePanelOpen = true" in handler
    for forbidden in ("onSendQuestion(", "onNewChat(", "attachments =", "onConfirmLocalDocumentAiTransferChange("):
        assert forbidden not in handler


def test_dossier_followup_is_staged_only_after_successful_scoped_restore():
    home = NATIVE.read_text(encoding="utf-8")
    activity = (ROOT / "android/app/src/main/java/fr/dikevia/commercial/NativePreviewActivity.kt").read_text()
    resume = home.split("canResume = ", 1)[1].split("onDismiss =", 1)[0]
    for guard in ("!sending", "question.isBlank()", "attachments.isEmpty()", "!confirmLocalDocumentAiTransfer"):
        assert guard in resume
    assert resume.index("onRestoreDossierChat(conversation)") < resume.index("question = request")
    assert "onSendQuestion" not in resume and "content.optString" not in resume
    restore = activity.split("private fun openChatHistory(", 1)[1].split("private fun deleteChatHistory", 1)[0]
    assert restore.index("conversationEpoch != restoreEpoch") < restore.index("conversationId = item.id") < restore.index("onRestored()")
    assert "onRestored()" not in restore.split("catch (error: Exception)", 1)[1]


def test_workspace_ergonomics_explains_tools_without_changing_actions():
    menu = (PREMIUM.parent / "JurisWorkspaceMenu.kt").read_text(encoding="utf-8")
    premium = PREMIUM.read_text(encoding="utf-8")
    assert "description = action.description" in menu
    assert "Préparer et reprendre une défense" in menu
    assert "Rechercher textes et jurisprudences" in menu
    assert "Retour à Juris" in menu
    assert "Ouvrir les outils syndicaux" in premium
    assert "double appui sur la sphère" in premium
    assert "fontSize = 16.sp, lineHeight = 27.sp" in premium
    assert "jurisAnswerParts(message.content, message.sources)" in premium


def test_union_menu_has_four_tools_and_new_conversations_default_to_fpt():
    menu = (PREMIUM.parent / "JurisWorkspaceMenu.kt").read_text(encoding="utf-8")
    home = NATIVE.read_text(encoding="utf-8")
    premium = PREMIUM.read_text(encoding="utf-8")
    activity = (ROOT / "android/app/src/main/java/fr/dikevia/commercial/NativePreviewActivity.kt").read_text()
    assert "WorkspaceAction.CONTEXT" not in menu
    assert "WorkspaceAction.CONTEXT" not in home
    assert 'DrawerLink("Paramètres", "Employeur, organisation et confidentialité"' in premium
    assert 'listOf("FPT" to "Territoriale", "FPE" to "État", "FPH" to "Hospitalière")' not in home
    assert "onEmployerChange(code)" in home
    assert "onSelectOrganization(organization.id)" in home
    assert "Autoriser, pour cette demande, la transmission" in home
    new_chat = activity.split("private fun startNewChat()", 1)[1].split("private suspend fun", 1)[0]
    assert 'publicService = "FPT"' in new_chat
    assert "publicService = item.publicService" in activity


def test_territory_setup_is_local_scoped_and_never_changes_legal_employer():
    home = NATIVE.read_text(encoding="utf-8")
    setup = (PREMIUM.parent / "TerritorySetup.kt").read_text(encoding="utf-8")
    assert "territoryChoice == null" in home
    assert "Modifier ma commune" in home
    assert "INSTALLATION_TERRITORY_SCOPE.takeUnless { administrationEdition }" in home
    assert "employerName" in setup
    assert "required = needsTerritory" in home
    assert "context.noBackupFilesDir" in setup
    assert 'payload.getString("sub")' in setup
    assert "organizationId" in setup
    assert "https://geo.api.gouv.fr" in setup
    assert "/departements/$department/communes" in setup
    assert "communeCode" in setup and "departmentCode" in setup
    assert "onEmployerChange(" not in setup
    assert "onSendQuestion(" not in setup


def test_territory_drawer_identifies_workplace_without_claiming_legal_employer():
    home = NATIVE.read_text(encoding="utf-8")
    premium = PREMIUM.read_text(encoding="utf-8")
    setup = (PREMIUM.parent / "TerritorySetup.kt").read_text(encoding="utf-8")
    assert 'Commune de travail : ${it.commune.name}' in home
    assert "organizationLabel = if (authenticated)" in home
    assert "Votre espace syndical" in premium
    assert "Gérer mes préférences" in premium
    assert "remember(scope, choosingDepartment, requestedDepartment, retry)" in setup
    assert "!loading && !failure && entries.any { it.code == commune?.code }" in setup


def test_chat_layout_prioritizes_readable_answers_and_keeps_reference_rendering():
    premium = PREMIUM.read_text(encoding="utf-8")
    card = premium.split("private fun MessageCard(", 1)[1].split("internal fun PremiumJurisConversation(", 1)[0]
    assert "contentAlignment = Alignment.CenterEnd" in card
    assert "Modifier.fillMaxWidth(0.94f).background(Color(0xFF151C28)" in card
    assert "Modifier.fillMaxWidth().padding(horizontal = 2.dp, vertical = 6.dp)" in card
    assert "jurisAnswerParts(message.content, message.sources)" in card
    assert "LinkAnnotation.Url(part.url" in card
    assert "SelectionContainer" in card
    for action in ("onCopy(display.text)", "onRead(display.text)", "onExport(display.text)", "onStopReading"):
        assert action in card


def test_dossier_workspace_groups_existing_content_without_altering_workflow():
    workspace = (PREMIUM.parent / "DossierWorkspace.kt").read_text(encoding="utf-8")
    assert "Rechercher une discussion" in workspace
    for title in ("Synthèse", "Chronologie et pièces", "Défense et démarches",
                  "Points à vérifier", "Analyses juridiques", "Sources juridiques"):
        assert f'DossierGroup("{title}"' in workspace
    assert 'analysis.optString("verification_status")' in workspace
    assert 'analysis.optJSONArray("source_numbers")' in workspace
    assert 'DossierSection("Avertissement", content.optString("warning"))' in workspace
    assert "onResume(item, question)" in workspace
    assert "dossier = onSaveDossier(current, changes)" in workspace
    assert "onDownloadDossierPdf(id)" in workspace


def test_instance_workspace_shows_preparation_before_save_and_preserves_existing_actions():
    home = NATIVE.read_text(encoding="utf-8")
    form = home.split("if (instancePanelOpen && !administrationEdition)", 1)[1].split(
        "if (territorySetupOpen", 1
    )[0]
    assert form.index('InstanceStep("1", "Préparer la séance"') < form.index(
        'InstanceStep("2", "Examiner la préparation"'
    ) < form.index("InstancePreparationContent(instancePreparation)") < form.index(
        'InstanceStep("3", "Enregistrer la séance"'
    )
    assert "onPrepareInstance(it, preparationInput, sessionDate.trim().ifBlank { null })" in form
    assert "onSaveSession(code, title, sessionDate, sessionMinutes, preparationToSave)" in form
    assert "if (currentPreparationMatches)" in form
    assert "onSendQuestion(buildJurisInstancePrompt(instancePreparation), emptyList())" in form
    assert "visibleSessions.take(20).forEach" in form
    assert "Afficher les dossiers" in form


def test_reference_panel_preserves_inline_citations_and_does_not_invent_public_links():
    premium = PREMIUM.read_text(encoding="utf-8")
    panel = premium.split("private fun AnswerReferences(", 1)[1].split("private fun MessageCard(", 1)[0]
    assert "jurisReferenceEntries(message.content, message.sources)" in panel
    assert "Citées dans cette réponse" in panel
    assert "Autres sources à consulter" in panel
    assert "val url = entry.source.url" in panel
    assert "if (url != null)" in panel and "LinkAnnotation.Url(url" in panel
    assert "Lien public non disponible" in panel
    assert "AnswerReferences(message)" in premium
    assert "jurisAnswerParts(message.content, message.sources)" in premium


def test_attachment_panel_stays_compact_and_retains_explicit_consent():
    home = NATIVE.read_text(encoding="utf-8")
    assert "Pièces en préparation" in home
    assert "Voir les pièces" in home
    assert "attachmentSizeLabel(totalBytes)" in home
    assert "attachmentTypeLabel(attachment.fileName)" in home
    assert "heightIn(max = 132.dp).verticalScroll" in home
    assert "attachments = attachments.filterIndexed { idx, _ -> idx != index }" in home
    assert "onCreateZip(attachments.toList())" in home
    assert "checked = confirmLocalDocumentAiTransfer" in home
    assert "onCheckedChange = onConfirmLocalDocumentAiTransferChange" in home
    assert "(attachments.isEmpty() || confirmLocalDocumentAiTransfer)" in home


def test_tutorial_is_replayable_local_and_never_submits_real_actions():
    home = NATIVE.read_text(encoding="utf-8")
    premium = PREMIUM.read_text(encoding="utf-8")
    tutorial = (PREMIUM.parent / "JurisTutorial.kt").read_text(encoding="utf-8")
    assert "!tutorialSeen(context, activeTerritoryScope)" in home
    assert "tutorialOpen && !territorySetupOpen && !welcomeOpen && !needsTerritory" in home
    assert "JurisWelcome(onContinue" in home
    assert "markWelcomeSeen(context)" in home
    assert "markTutorialSeen(context, it)" in home
    assert 'DrawerLink("Guide de prise en main"' in premium
    assert "onTutorial = {" in home
    assert "onDoubleTap = { orbOpened = true }" in tutorial
    assert "Exemple fictif uniquement" in tutorial
    assert "checked = sampleConsent" in tutorial
    assert "Aucun dossier réel" in tutorial
    for forbidden in ("onSendQuestion(", "onPrepareInstance(", "onSaveSession(", "onConfirmLocalDocumentAiTransferChange("):
        assert forbidden not in tutorial


def test_first_use_sequence_is_independent_of_login_and_organization():
    home = NATIVE.read_text(encoding="utf-8")
    setup = (PREMIUM.parent / "TerritorySetup.kt").read_text(encoding="utf-8")
    assert home.index("JurisWelcome(onContinue") < home.index("TerritorySetupDialog(") < home.index("JurisTutorial(")
    assert 'if (territorySetupOpen && activeTerritoryScope != null && !welcomeOpen)' in home
    assert 'tutorialOpen && !territorySetupOpen && !welcomeOpen && !needsTerritory' in home
    assert '.put("employerName", choice.employerName)' in setup
    assert 'else -> "NATIONAL"' in setup
    assert "Recharger les organisations" in home


def test_radial_menu_explains_blocked_tools_and_offers_recovery_without_bypassing_access():
    home = NATIVE.read_text(encoding="utf-8")
    menu = (PREMIUM.parent / "JurisWorkspaceMenu.kt").read_text(encoding="utf-8")
    assert "unavailableAction = if (!authenticated || selectedOrganizationId == null)" in home
    assert "if (!authenticated) onSignIn()" in home
    assert "else if (organizations.isEmpty()) onRetryOrganizations()" in home
    assert "TextButton(onClick = unavailableAction)" in menu
    assert "canWork = authenticated && selectedOrganizationId != null && !sending" in home


def test_compact_composer_and_system_insets_keep_original_actions():
    home = NATIVE.read_text(encoding="utf-8")
    premium = PREMIUM.read_text(encoding="utf-8")
    activity = (ROOT / "android/app/src/main/java/fr/dikevia/commercial/NativePreviewActivity.kt").read_text()
    assert ".background(if (administrationEdition) Glacier else JurisVisuals.Background)" in home
    assert "window.decorView.setBackgroundColor(dark)" in activity
    assert "WindowCompat.setDecorFitsSystemWindows(window, false)" in activity
    assert "BasicTextField(" in home
    assert 'Text("Joindre un fichier")' in home
    assert 'Text("Photographier un document")' in home
    assert "Dicter une question à JURIS" in home
    assert "if (question.isBlank() && attachments.isEmpty())" in home
    assert "Text(readingDisplay" in premium
    assert "onCopy(display.text)" in premium
    assert "onExport(display.text)" in premium


def test_native_auth_restores_secure_credentials_without_forcing_browser_login():
    activity = (ROOT / "android/app/src/main/java/fr/dikevia/commercial/NativePreviewActivity.kt").read_text()
    auth = (ROOT / "android/app/src/main/java/fr/dikevia/commercial/core/auth/Auth0NativeAuth.kt").read_text()
    home = NATIVE.read_text(encoding="utf-8")
    restore = activity.split("private fun restoreNativeSession()", 1)[1].split("private fun clearPrivateNativeState()", 1)[0]
    assert "restoringSession || loginInProgress || authenticated" in restore
    assert "auth.restore(" in restore and "auth.login(" not in restore
    assert "credentialsManager.getCredentials(" in auth
    assert "credentialsManager.saveCredentials(credentials)" in auth
    assert "SESSION_SAVED refresh_available=" in auth
    assert "SESSION_RESTORED refresh_available=" in auth
    assert "Réessayer la restauration" in home
    assert "enabled = !restoringSession && !loginInProgress" in home
    assert "auth.clearLocalSession()" in activity


def test_juris_conversation_uses_vector_justice_balance_without_changing_orb():
    premium = PREMIUM.read_text(encoding="utf-8")
    emblem = (PREMIUM.parent / "JurisJusticeEmblem.kt").read_text(encoding="utf-8")
    assert "JurisJusticeEmblem(animated = animateEmblem)" in premium
    assert "val latestAnswerIndex = messages.indexOfLast" in premium
    assert "MessageCard(message, index == latestAnswerIndex" in premium
    assert 'Text("✦"' not in premium.split("private fun MessageCard(", 1)[1]
    assert "Canvas(" in emblem and "RepeatMode.Reverse" in emblem
    assert "durationMillis = 1800" in emblem
    assert "if (animated)" in emblem and "tilt?.value ?: 0f" in emblem
    assert "InteractiveJurisOrb(" in premium

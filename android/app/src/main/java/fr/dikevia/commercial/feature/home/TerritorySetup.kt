package fr.dikevia.commercial.feature.home

import android.content.Context
import android.util.AtomicFile
import android.util.Base64
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest
import java.text.Normalizer
import java.util.Locale

internal data class TerritoryItem(val code: String, val name: String)
internal data class TerritoryChoice(val department: TerritoryItem, val commune: TerritoryItem)

// Local preference only. The restored Auth0 ID token is used for namespacing,
// never as a new authorization mechanism. No token is stored or sent to API Géo.
internal fun territoryPreferenceScope(idToken: String?, organizationId: String?): String? {
    if (idToken.isNullOrBlank() || organizationId.isNullOrBlank()) return null
    return runCatching {
        val payload = JSONObject(String(Base64.decode(idToken.split(".")[1],
            Base64.URL_SAFE or Base64.NO_PADDING or Base64.NO_WRAP), Charsets.UTF_8))
        val issuer = payload.getString("iss").takeIf { it.isNotBlank() } ?: error("issuer")
        val subject = payload.getString("sub").takeIf { it.isNotBlank() } ?: error("subject")
        MessageDigest.getInstance("SHA-256")
            .digest(JSONArray(listOf(issuer, subject, organizationId)).toString().toByteArray(Charsets.UTF_8))
            .joinToString("") { "%02x".format(it.toInt() and 255) }
    }.getOrNull()
}

private fun territoryFile(context: Context, scope: String): AtomicFile {
    require(scope.matches(Regex("[a-f0-9]{64}")))
    return AtomicFile(File(context.noBackupFilesDir, "territory-$scope.json"))
}

internal fun readTerritory(context: Context, scope: String): TerritoryChoice? = runCatching {
    val json = JSONObject(String(territoryFile(context, scope).readFully(), Charsets.UTF_8))
    TerritoryChoice(
        TerritoryItem(json.getString("departmentCode"), json.getString("departmentName")),
        TerritoryItem(json.getString("communeCode"), json.getString("communeName"))
    ).also {
        require(it.department.code.matches(Regex("[0-9A-Z]{2,3}")))
        require(it.commune.code.matches(Regex("[0-9A-Z]{5}")))
        require(it.department.name.isNotBlank() && it.commune.name.isNotBlank())
    }
}.getOrNull()

private fun saveTerritory(context: Context, scope: String, choice: TerritoryChoice) {
    val file = territoryFile(context, scope)
    val json = JSONObject()
        .put("departmentCode", choice.department.code).put("departmentName", choice.department.name)
        .put("communeCode", choice.commune.code).put("communeName", choice.commune.name)
    val stream = file.startWrite()
    try {
        stream.write(json.toString().toByteArray(Charsets.UTF_8))
        file.finishWrite(stream)
    } catch (error: Exception) {
        file.failWrite(stream)
        throw error
    }
}

private suspend fun loadTerritoryItems(department: String?): List<TerritoryItem> = withContext(Dispatchers.IO) {
    require(department == null || department.matches(Regex("[0-9A-Z]{2,3}")))
    val path = if (department == null) "/departements" else "/departements/$department/communes"
    val connection = URL("https://geo.api.gouv.fr$path?fields=nom,code").openConnection() as HttpURLConnection
    try {
        connection.connectTimeout = 8000
        connection.readTimeout = 12000
        connection.instanceFollowRedirects = false
        connection.setRequestProperty("Accept", "application/json")
        check(connection.responseCode == 200)
        val output = java.io.ByteArrayOutputStream()
        connection.inputStream.use { input ->
            val buffer = ByteArray(8192)
            while (true) {
                val count = input.read(buffer)
                if (count < 0) break
                require(output.size() + count <= 2 * 1024 * 1024)
                output.write(buffer, 0, count)
            }
        }
        val json = JSONArray(output.toString("UTF-8"))
        val pattern = if (department == null) Regex("[0-9A-Z]{2,3}") else Regex("[0-9A-Z]{5}")
        val result = (0 until json.length()).map { index ->
            val entry = json.getJSONObject(index)
            TerritoryItem(entry.getString("code"), entry.getString("nom")).also {
                require(it.code.matches(pattern) && it.name.isNotBlank())
            }
        }.distinctBy { it.code }
        check(result.isNotEmpty())
        if (department == null) result.sortedBy { it.code }
        else result.sortedBy { territorySearchKey(it.name) }
    } finally {
        connection.disconnect()
    }
}

private fun territorySearchKey(value: String): String =
    Normalizer.normalize(value, Normalizer.Form.NFD)
        .replace(Regex("\\p{M}+"), "").lowercase(Locale.ROOT)

@Composable
internal fun TerritorySetupDialog(
    scope: String,
    initial: TerritoryChoice?,
    onSaved: (TerritoryChoice) -> Unit,
    onDismiss: () -> Unit
) {
    val context = LocalContext.current
    var department by remember(scope) { mutableStateOf(initial?.department) }
    var commune by remember(scope) { mutableStateOf(initial?.commune) }
    var choosingDepartment by remember(scope) { mutableStateOf(initial == null) }
    var query by remember(scope) { mutableStateOf("") }
    var retry by remember(scope) { mutableStateOf(0) }
    var saveError by remember(scope) { mutableStateOf(false) }
    val requestedDepartment = if (choosingDepartment) null else department?.code
    // A changed department immediately hides the previous results, even
    // before the new request starts. Cancelled requests cannot restore them.
    var entries by remember(scope, choosingDepartment, requestedDepartment, retry) {
        mutableStateOf<List<TerritoryItem>>(emptyList())
    }
    var loading by remember(scope, choosingDepartment, requestedDepartment, retry) { mutableStateOf(true) }
    var failure by remember(scope, choosingDepartment, requestedDepartment, retry) { mutableStateOf(false) }
    LaunchedEffect(scope, choosingDepartment, requestedDepartment, retry) {
        loading = true
        failure = false
        entries = emptyList()
        try {
            entries = loadTerritoryItems(requestedDepartment)
        } catch (cancel: CancellationException) {
            throw cancel
        } catch (_: Exception) {
            failure = true
        } finally {
            loading = false
        }
    }
    val matching = remember(entries, query) {
        val needle = territorySearchKey(query.trim())
        entries.filter { territorySearchKey(it.name).contains(needle) || it.code.lowercase(Locale.ROOT).contains(needle) }
    }
    Dialog(onDismissRequest = onDismiss) {
        Surface(shape = RoundedCornerShape(24.dp), color = JurisVisuals.Background,
            contentColor = JurisVisuals.Text) {
            Column(Modifier.fillMaxWidth().padding(16.dp), verticalArrangement = Arrangement.spacedBy(9.dp)) {
                Text("DIKÉVIA · FPT", color = JurisVisuals.Accent, fontSize = 12.sp)
                Text("Votre commune de travail", fontSize = 21.sp, fontWeight = FontWeight.SemiBold)
                Text("Choisissez votre département puis votre commune. Votre choix sera mémorisé sur cet appareil.",
                    color = JurisVisuals.Muted, fontSize = 13.sp)
                if (department != null) {
                    TextButton(onClick = {
                        choosingDepartment = true
                        query = ""
                        commune = null
                    }) { Text("Département : ${department!!.code} — ${department!!.name} · Modifier", color = JurisVisuals.Accent) }
                }
                Text(if (choosingDepartment) "1. Département" else "2. Commune",
                    fontWeight = FontWeight.Medium)
                OutlinedTextField(value = query, onValueChange = { query = it },
                    modifier = Modifier.fillMaxWidth(), singleLine = true,
                    label = { Text(if (choosingDepartment) "Nom ou code du département" else "Nom ou code INSEE") },
                    colors = OutlinedTextFieldDefaults.colors(
                        focusedTextColor = JurisVisuals.Text, unfocusedTextColor = JurisVisuals.Text,
                        focusedLabelColor = JurisVisuals.Accent, unfocusedLabelColor = JurisVisuals.Muted,
                        focusedBorderColor = JurisVisuals.Accent, unfocusedBorderColor = JurisVisuals.Stroke,
                        cursorColor = JurisVisuals.Accent))
                when {
                    loading -> CircularProgressIndicator(color = JurisVisuals.Accent)
                    failure -> {
                        Text("Le référentiel officiel est indisponible. Vérifiez la connexion.", color = JurisVisuals.Muted)
                        TextButton(onClick = { retry++ }) { Text("Réessayer", color = JurisVisuals.Accent) }
                    }
                    else -> {
                        if (matching.isEmpty()) Text("Aucun résultat", color = JurisVisuals.Muted)
                        LazyColumn(Modifier.fillMaxWidth().heightIn(max = 210.dp)) {
                            items(matching, key = { it.code }) { item ->
                                TextButton(modifier = Modifier.fillMaxWidth(), onClick = {
                                    if (choosingDepartment) {
                                        department = item
                                        commune = null
                                        query = ""
                                        choosingDepartment = false
                                    } else {
                                        commune = item
                                    }
                                }) {
                                    Text("${item.code} — ${item.name}" +
                                        if (!choosingDepartment && commune?.code == item.code) " ✓" else "",
                                        color = JurisVisuals.Text)
                                }
                            }
                        }
                    }
                }
                commune?.let { Text("Commune retenue : ${it.name} (${it.code})", color = JurisVisuals.Accent) }
                Text("La commune de travail ne détermine pas à elle seule votre employeur juridique. Les paramètres employeur restent distincts.",
                    color = JurisVisuals.Muted, fontSize = 12.sp)
                if (saveError) Text("Impossible d’enregistrer le choix. Réessayez.", color = JurisVisuals.Muted)
                Button(modifier = Modifier.fillMaxWidth(), enabled = department != null && commune != null && !choosingDepartment &&
                        !loading && !failure && entries.any { it.code == commune?.code },
                    onClick = {
                        val choice = TerritoryChoice(department!!, commune!!)
                        try {
                            saveTerritory(context, scope, choice)
                            onSaved(choice)
                        } catch (_: Exception) { saveError = true }
                    }) { Text("Enregistrer ma commune") }
                TextButton(onClick = onDismiss) { Text(if (initial == null) "Configurer plus tard" else "Annuler", color = JurisVisuals.Accent) }
            }
        }
    }
}

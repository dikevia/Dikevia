package fr.dikevia.commercial.core.auth

import androidx.fragment.app.FragmentActivity
import android.content.Context
import android.util.Log
import com.auth0.android.Auth0
import com.auth0.android.authentication.AuthenticationAPIClient
import com.auth0.android.authentication.AuthenticationException
import com.auth0.android.authentication.storage.CredentialsManagerException
import com.auth0.android.authentication.storage.SecureCredentialsManager
import com.auth0.android.authentication.storage.SharedPreferencesStorage
import com.auth0.android.callback.Callback
import com.auth0.android.provider.WebAuthProvider
import com.auth0.android.result.Credentials
import fr.dikevia.commercial.BuildConfig

/**
 * Native Auth0 Authorization Code + PKCE client.
 * The Native Client ID is public configuration. No client secret is accepted.
 * Credentials are encrypted by Auth0's SecureCredentialsManager.
 */
class Auth0NativeAuth(
    context: Context,
    private val hostActivity: FragmentActivity
) {
    private val appContext = context.applicationContext
    private val account = Auth0.getInstance(BuildConfig.AUTH0_CLIENT_ID, BuildConfig.AUTH0_DOMAIN)
    private val authentication = AuthenticationAPIClient(account)
    // Encrypted Android Keystore-backed storage without forcing a biometric prompt
    // on every app launch. Auth0 still refreshes credentials through the SDK.
    private val credentialsManager = SecureCredentialsManager(
        appContext,
        account,
        SharedPreferencesStorage(appContext)
    )

    private fun configurationDiagnostic(): String {
        val clientIdPresent = BuildConfig.AUTH0_CLIENT_ID.isNotBlank() &&
            BuildConfig.AUTH0_CLIENT_ID != "AUTH0_NATIVE_CLIENT_ID_REQUIRED"
        val domainPresent = BuildConfig.AUTH0_DOMAIN.isNotBlank()
        return "Configuration native — Client ID : ${if (clientIdPresent) "présent" else "absent"} ; domaine : ${if (domainPresent) "présent" else "absent"} ; application : ${BuildConfig.APPLICATION_ID}."
    }

    fun isConfigured(): Boolean =
        BuildConfig.AUTH0_CLIENT_ID.isNotBlank() &&
            BuildConfig.AUTH0_CLIENT_ID != "AUTH0_NATIVE_CLIENT_ID_REQUIRED" &&
            BuildConfig.AUTH0_DOMAIN.isNotBlank()

    fun login(
        onSuccess: (Credentials) -> Unit,
        onError: (String) -> Unit
    ) {
        if (!isConfigured()) {
            onError("La connexion native n'est pas configurée. ${configurationDiagnostic()}")
            return
        }
        try {
            WebAuthProvider.login(account)
                .withScheme("${BuildConfig.APPLICATION_ID}.auth0")
                .withAudience(BuildConfig.AUTH0_API_AUDIENCE)
                .withScope(BuildConfig.AUTH0_OIDC_SCOPES)
                .start(hostActivity, object : Callback<Credentials, AuthenticationException> {
                    override fun onFailure(error: AuthenticationException) {
                        onError(if (error.isAuthenticationCanceled) {
                            "Connexion annulée."
                        } else {
                            "Échec de l'authentification Auth0 : ${error.message ?: "erreur non précisée"}"
                        })
                    }

                    override fun onSuccess(credentials: Credentials) {
                        try {
                            credentialsManager.saveCredentials(credentials)
                            Log.i("DikeviaAuth", "SESSION_SAVED refresh_available=${!credentials.refreshToken.isNullOrBlank()}")
                            onSuccess(credentials)
                        } catch (_: CredentialsManagerException) {
                            onError("La session a été obtenue mais son stockage sécurisé a échoué.")
                        }
                    }
                })
        } catch (error: Exception) {
            onError("Impossible de lancer la connexion Auth0 : ${error.message ?: error.javaClass.simpleName}. ${configurationDiagnostic()}")
        }
    }

    fun restore(
        onSuccess: (Credentials) -> Unit,
        onUnavailable: (Boolean) -> Unit
    ) {
        // A valid cached token or refresh token is sufficient. Do not start
        // an interactive browser login merely because token renewal failed.
        if (!credentialsManager.hasValidCredentials()) {
            Log.i("DikeviaAuth", "SESSION_RESTORE_UNAVAILABLE reason=no_valid_credentials")
            onUnavailable(false)
            return
        }
        credentialsManager.getCredentials(object : Callback<Credentials, CredentialsManagerException> {
            override fun onFailure(error: CredentialsManagerException) {
                // Never log tokens, exception messages or personal identifiers.
                Log.w("DikeviaAuth", "SESSION_RESTORE_FAILED cause=${error.cause?.javaClass?.simpleName ?: error.javaClass.simpleName}")
                onUnavailable(true)
            }

            override fun onSuccess(credentials: Credentials) {
                Log.i("DikeviaAuth", "SESSION_RESTORED refresh_available=${!credentials.refreshToken.isNullOrBlank()}")
                onSuccess(credentials)
            }
        })
    }

    fun logout(
        onComplete: () -> Unit,
        onError: (String) -> Unit
    ) {
        WebAuthProvider.logout(account)
            .withScheme("${BuildConfig.APPLICATION_ID}.auth0")
            .start(hostActivity, object : Callback<Void?, AuthenticationException> {
                override fun onFailure(error: AuthenticationException) {
                    onError("La déconnexion Auth0 n'a pas abouti.")
                }

                override fun onSuccess(result: Void?) {
                    credentialsManager.clearCredentials()
                    onComplete()
                }
            })
    }

    fun clearLocalSession() {
        credentialsManager.clearCredentials()
    }
}

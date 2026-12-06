package com.kalikadevijewelers.app

import android.annotation.SuppressLint
import android.content.ActivityNotFoundException
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.webkit.CookieManager
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeOut
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.systemBars
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView

private const val START_URL = "https://kalikadevigold.dpdns.org/?source=pwa"
private const val SHOP_HOST = "kalikadevigold.dpdns.org"
private val ObsidianDark = Color(0xFF121212)
private val RubyRed = Color(0xFFFA2044)
private val GoldAccent = Color(0xFFE7B85A)

class MainActivity : ComponentActivity() {
  private var filePathCallback: ValueCallback<Array<Uri>>? = null

  private val filePickerLauncher =
    registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
      val uris = WebChromeClient.FileChooserParams.parseResult(result.resultCode, result.data)
      filePathCallback?.onReceiveValue(uris)
      filePathCallback = null
    }

  override fun onCreate(savedInstanceState: Bundle?) {
    super.onCreate(savedInstanceState)

    val darkBar = SystemBarStyle.dark(0xFF121212.toInt())
    enableEdgeToEdge(statusBarStyle = darkBar, navigationBarStyle = darkBar)

    setContent {
      KalikadeviGoldAppScreen(
        onShowFileChooser = { callback, params ->
          filePathCallback?.onReceiveValue(null)
          filePathCallback = callback
          val intent =
            params?.createIntent()
              ?: Intent(Intent.ACTION_GET_CONTENT).apply {
                addCategory(Intent.CATEGORY_OPENABLE)
                type = "image/*"
              }
          try {
            filePickerLauncher.launch(intent)
            true
          } catch (_: ActivityNotFoundException) {
            filePathCallback?.onReceiveValue(null)
            filePathCallback = null
            false
          }
        },
      )
    }
  }

  override fun onPause() {
    super.onPause()
    CookieManager.getInstance().flush()
  }
}

@SuppressLint("SetJavaScriptEnabled")
@Composable
private fun KalikadeviGoldAppScreen(
  onShowFileChooser: (ValueCallback<Array<Uri>>, WebChromeClient.FileChooserParams?) -> Boolean,
) {
  val context = LocalContext.current
  var webViewRef by remember { mutableStateOf<WebView?>(null) }
  var canGoBack by remember { mutableStateOf(false) }
  var isLoading by remember { mutableStateOf(true) }
  var firstLoadDone by remember { mutableStateOf(false) }
  var hasError by remember { mutableStateOf(false) }
  var loadProgress by remember { mutableFloatStateOf(0f) }

  BackHandler(enabled = canGoBack) {
    webViewRef?.goBack()
  }

  fun openExternalUri(uri: Uri) {
    try {
      context.startActivity(Intent(Intent.ACTION_VIEW, uri))
    } catch (_: ActivityNotFoundException) {}
  }

  Box(
    modifier =
      Modifier
        .fillMaxSize()
        .background(ObsidianDark)
        .windowInsetsPadding(WindowInsets.systemBars),
  ) {
    AndroidView(
      modifier = Modifier.fillMaxSize(),
      factory = { ctx ->
        WebView(ctx).apply {
          setBackgroundColor(0xFF121212.toInt())
          settings.javaScriptEnabled = true
          settings.domStorageEnabled = true
          settings.databaseEnabled = true
          settings.loadWithOverviewMode = true
          settings.useWideViewPort = true
          settings.cacheMode = WebSettings.LOAD_DEFAULT
          settings.userAgentString = "${settings.userAgentString} KalikadeviGoldAndroidApp/1.0"

          val webViewInstance = this
          CookieManager.getInstance().apply {
            setAcceptCookie(true)
            setAcceptThirdPartyCookies(webViewInstance, true)
          }

          webViewClient =
            object : WebViewClient() {
              override fun onPageStarted(view: WebView?, url: String?, favicon: android.graphics.Bitmap?) {
                isLoading = true
                hasError = false
                canGoBack = view?.canGoBack() == true
              }

              override fun onPageFinished(view: WebView?, url: String?) {
                isLoading = false
                firstLoadDone = true
                canGoBack = view?.canGoBack() == true
                CookieManager.getInstance().flush()
              }

              override fun onReceivedError(
                view: WebView?,
                request: WebResourceRequest?,
                error: WebResourceError?,
              ) {
                if (request?.isForMainFrame == true) {
                  hasError = true
                  isLoading = false
                  firstLoadDone = true
                }
              }

              override fun shouldOverrideUrlLoading(view: WebView?, request: WebResourceRequest?): Boolean {
                val uri = request?.url ?: return false
                val scheme = uri.scheme?.lowercase().orEmpty()
                val host = uri.host?.lowercase().orEmpty()

                val isExternalScheme = scheme in listOf("tel", "mailto", "whatsapp", "geo")
                val isExternalAppHost =
                  host == "wa.me" ||
                    host == "api.whatsapp.com" ||
                    host == "maps.app.goo.gl" ||
                    host == "maps.google.com"
                val isOutsideDomain = (scheme == "http" || scheme == "https") && !host.endsWith(SHOP_HOST)

                if (isExternalScheme || isExternalAppHost || isOutsideDomain) {
                  openExternalUri(uri)
                  return true
                }
                return false
              }
            }

          webChromeClient =
            object : WebChromeClient() {
              override fun onProgressChanged(view: WebView?, newProgress: Int) {
                loadProgress = newProgress / 100f
              }

              override fun onShowFileChooser(
                webView: WebView?,
                filePathCallback: ValueCallback<Array<Uri>>?,
                fileChooserParams: FileChooserParams?,
              ): Boolean {
                if (filePathCallback == null) return false
                return onShowFileChooser(filePathCallback, fileChooserParams)
              }
            }

          loadUrl(START_URL)
          webViewRef = this
        }
      },
    )

    if (isLoading && !hasError && firstLoadDone) {
      LinearProgressIndicator(
        progress = { loadProgress.coerceIn(0.05f, 1f) },
        modifier = Modifier.fillMaxWidth().height(3.dp).align(Alignment.TopCenter),
        color = RubyRed,
        trackColor = Color.Transparent,
      )
    }

    if (hasError) {
      Column(
        modifier = Modifier.fillMaxSize().background(ObsidianDark).padding(24.dp),
        verticalArrangement = Arrangement.Center,
        horizontalAlignment = Alignment.CenterHorizontally,
      ) {
        Image(
          painter = painterResource(id = R.drawable.ic_launcher_foreground),
          contentDescription = "Kalikadevi Gold",
          modifier = Modifier.size(88.dp).clip(RoundedCornerShape(18.dp)),
        )
        Spacer(modifier = Modifier.height(16.dp))
        Text(
          text = "Unable to Connect",
          color = Color.White,
          fontSize = 20.sp,
          fontWeight = FontWeight.Bold,
        )
        Spacer(modifier = Modifier.height(8.dp))
        Text(
          text = "Please check your mobile data or Wi-Fi connection and tap Retry.",
          color = Color(0xFFCCCCCC),
          fontSize = 14.sp,
          textAlign = TextAlign.Center,
        )
        Spacer(modifier = Modifier.height(20.dp))
        Button(
          onClick = {
            hasError = false
            isLoading = true
            webViewRef?.let { wv -> if (wv.url.isNullOrBlank()) wv.loadUrl(START_URL) else wv.reload() }
          },
          colors = ButtonDefaults.buttonColors(containerColor = RubyRed, contentColor = Color.White),
        ) {
          Text("Retry Connection")
        }
        Spacer(modifier = Modifier.height(10.dp))
        OutlinedButton(onClick = { openExternalUri(Uri.parse("tel:+919980084378")) }) {
          Text("Call Shop (+91 99800 84378)", color = GoldAccent)
        }
      }
    }

    AnimatedVisibility(
      visible = !firstLoadDone && !hasError,
      exit = fadeOut(),
    ) {
      Column(
        modifier = Modifier.fillMaxSize().background(ObsidianDark),
        verticalArrangement = Arrangement.Center,
        horizontalAlignment = Alignment.CenterHorizontally,
      ) {
        Image(
          painter = painterResource(id = R.drawable.ic_launcher_foreground),
          contentDescription = "Kalikadevi Gold",
          modifier = Modifier.size(104.dp).clip(RoundedCornerShape(22.dp)),
        )
        Spacer(modifier = Modifier.height(16.dp))
        Text(
          text = "KALIKADEVI GOLD",
          color = Color.White,
          fontSize = 22.sp,
          fontWeight = FontWeight.Bold,
        )
        Text(
          text = "Kokatnur • Umesh Pattar",
          color = GoldAccent,
          fontSize = 13.sp,
        )
        Spacer(modifier = Modifier.height(22.dp))
        CircularProgressIndicator(color = RubyRed, modifier = Modifier.size(28.dp), strokeWidth = 3.dp)
      }
    }
  }
}

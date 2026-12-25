package io.github.greenhouse;

import android.view.View;
import android.view.Window;
import androidx.core.graphics.Insets;
import androidx.core.view.ViewCompat;
import androidx.core.view.WindowCompat;
import androidx.core.view.WindowInsetsCompat;
import androidx.core.view.WindowInsetsCompat.Type;
import androidx.core.view.WindowInsetsControllerCompat;
import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;

/** 屏幕适配：内容延伸至状态栏和导航栏下方，并将其尺寸传给网页；键盘弹出时上移页面 */
@CapacitorPlugin(name = "Screen")
public class ScreenPlugin extends Plugin {
    static volatile boolean ready = false;

    @Override
    public void load() {
        ready = false;
        Window window = getActivity().getWindow();
        WindowCompat.setDecorFitsSystemWindows(window, false);
        ViewCompat.setOnApplyWindowInsetsListener((View) getBridge().getWebView().getParent(), (v, all) -> {
            Insets bars = all.getInsets(Type.systemBars() | Type.displayCutout());
            int keyboard = all.getInsets(Type.ime()).bottom;
            v.setPadding(0, 0, 0, keyboard);
            float k = v.getResources().getDisplayMetrics().density;                     // 网页中 1 px 对应的物理像素数
            JSObject edges = new JSObject();
            edges.put("top", bars.top / k);
            edges.put("right", bars.right / k);
            edges.put("bottom", keyboard > 0 ? 0 : bars.bottom / k);
            edges.put("left", bars.left / k);
            notifyListeners("edges", edges, true);
            return WindowInsetsCompat.CONSUMED;
        });
    }

    /** 网页首帧已绘制 */
    @PluginMethod
    public void ready(PluginCall call) {
        ready = true;
        call.resolve();
    }

    /** 深色画面使用浅色状态栏文字 */
    @PluginMethod
    public void dark(PluginCall call) {
        boolean on = Boolean.TRUE.equals(call.getBoolean("on", false));
        getActivity().runOnUiThread(() -> {
            Window window = getActivity().getWindow();
            WindowInsetsControllerCompat bars = WindowCompat.getInsetsController(window, window.getDecorView());
            bars.setAppearanceLightStatusBars(!on);
            bars.setAppearanceLightNavigationBars(!on);
            call.resolve();
        });
    }
}

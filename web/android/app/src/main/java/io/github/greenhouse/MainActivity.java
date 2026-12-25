package io.github.greenhouse;

import android.os.Bundle;
import android.os.SystemClock;
import androidx.core.splashscreen.SplashScreen;
import com.getcapacitor.BridgeActivity;

public class MainActivity extends BridgeActivity {
    /** 启动画面保留至网页首帧绘制完成，最长 4 s，避免白屏 */
    @Override
    protected void onCreate(Bundle state) {
        long limit = SystemClock.uptimeMillis() + 4000;
        SplashScreen.installSplashScreen(this).setKeepOnScreenCondition(() -> !ScreenPlugin.ready && SystemClock.uptimeMillis() < limit);
        registerPlugin(ScreenPlugin.class);
        registerPlugin(UpdatePlugin.class);
        super.onCreate(state);
    }
}

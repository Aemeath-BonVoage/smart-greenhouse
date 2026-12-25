import java.io.File;
import java.security.KeyStore;
import java.security.PrivateKey;
import java.security.Signature;
import java.util.Base64;

/**
 * 为 APP 更新包签名，由 apk.py 调用。使用与安装包相同的密钥。
 * java Sign.java 密钥库 key        输出公钥
 * java Sign.java 密钥库 sign       对标准输入的内容签名，输出签名
 */
public class Sign {
    public static void main(String[] args) throws Exception {
        String alias = "androiddebugkey";                       // Android 调试密钥的名称和密码均为固定值
        char[] password = "android".toCharArray();
        KeyStore store = KeyStore.getInstance(new File(args[0]), password);
        byte[] out;
        if (args[1].equals("key")) {
            out = store.getCertificate(alias).getPublicKey().getEncoded();
        } else {
            Signature s = Signature.getInstance("SHA256withRSA");
            s.initSign((PrivateKey) store.getKey(alias, password));
            s.update(System.in.readAllBytes());
            out = s.sign();
        }
        System.out.print(Base64.getEncoder().encodeToString(out));
    }
}

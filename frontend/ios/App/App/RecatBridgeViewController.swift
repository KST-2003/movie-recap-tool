import UIKit
import Capacitor

/// The app's web view controller: registers the plugins that live inside the app target (not npm packages).
class RecatBridgeViewController: CAPBridgeViewController {
    override open func capacitorDidLoad() {
        bridge?.registerPluginInstance(RecatLiveActivityPlugin())
    }
}

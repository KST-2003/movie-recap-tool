import SwiftUI
import WidgetKit

@main
struct RecatLiveActivityBundle: WidgetBundle {
    var body: some Widget {
        if #available(iOS 16.2, *) {
            RecatLiveActivityWidget()
        }
    }
}

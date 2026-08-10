SalesUi = {}

SalesUi.modDirectory = g_currentModDirectory

function SalesUi:init()

    --ShopItemsFrame.onFrameOpen = Utils.appendedFunction(ShopItemsFrame.onFrameOpen, SalesUi.onItemFrameOpen)
    --ShopController.updateDisplayItems = Utils.prependedFunction(ShopController.updateDisplayItems, SalesUi.updateDisplayItems)
    --ShopItemsFrame.setDisplayItems = Utils.appendedFunction(ShopItemsFrame.setDisplayItems, SalesUi.setDisplayItems)
end

function SalesUi:updateDisplayItems(a,b,c,d,e,f,g)
    print(a)
end

function SalesUi:setDisplayItems(items)

end

function SalesUi:onItemFrameOpen()

end


SalesUi:init()
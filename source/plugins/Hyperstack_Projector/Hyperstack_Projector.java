/*
HyperStack Projector color
12 Aug 2018 by Jeff Hardin, Univ. of Wisconsin - jdhardin@wisc.edu

This plugin tries to recreate in a crude fashion the functionality
of the old Perkin-Elmer UltraView software, which would disaply moving
Z projections on the fly from 4d datasets.

This assumes an ImageJ Hyperstack. Requires ImageJ 1.5+.
Also works in Micro-Manager 1.4.22. 

The plugin relies on hiding the original Hyperstack window after grabbing 
its ImagePlus, removing the original window from the Window Manager menu, 
and then at the end restoring the hidden window. The main hyperstack window 
can't be hidden (as far as I can tell!) in Micro-Manager 2.0, but otherwise 
it works.

Currently implements projections as single images from single time 
point Z stacks, rather than overloading the drawing routines of ImageJ's 
Hyperstack class, which is probably what should be done.

Only with composite images there is an occasional bug: when using the Brightness/Contrast
palette in ImageJ remembers settings when moving to the next time point/Z plane,
except for the "Reset" button. Moving to another time point/Z plane shows the reset LUT.

In addition, the ZProjector routines seem to return colored images. If grayscale
is selected, these are set to gray using the Channel tool routine before being
displayed. This is crude!

A JAR is avaialble here:
http://worms.zoology.wisc.edu/ImageJ/Hyperstack_Projector.jar
*/

import ij.*;
import ij.process.*;
import ij.gui.*;
import java.awt.*;
import ij.plugin.*;
import ij.plugin.frame.*;
import java.awt.*;
import java.awt.image.*;
import java.awt.event.*;
import java.io.*;
import java.util.*;
import java.lang.Number;
import javax.swing.*;
import javax.swing.event.*;
import java.lang.Number.*;


public class Hyperstack_Projector implements PlugIn{ 

int window1, window2, totalProjectedSlices, startSlice =1, lastSlice =1, currentSlice =1, totalTimePoints =1, totalPlanes =1;
public ImagePlus imp, imp1, imp2, imp3, imp4, imp5;
ImageCanvas myCanvas;
public ImageWindow myWindow, myWindow2;
ZProjector myProjector;
boolean keyUp=false, keyDown=false, autoThresholdFrames=false, prevImageNotComposite=false;
double myMagnification = 1, myMin = 1, myMax = 1;
String myName;
int myX=1, myY=1, myW=1, myH=1;
Rectangle mySize, myRect;
Panel panel;
TextField projectionDepthField;
int origDisplayMode = IJ.GRAYSCALE;
int colorMode = 1, previousMode = 1;

	public void run(String arg) {
		imp = WindowManager.getCurrentImage();
		if ((imp == null) || !(imp.isHyperStack()) ) {IJ.beep(); IJ.showMessage("This plugin requires a HyperStack."); return;}
		myWindow = imp.getWindow();
		//origDisplayMode = imp.getDisplayMode();
		origDisplayMode = imp.getCompositeMode();
		//IJ.log("Display mode = " + origDisplayMode);
		if (origDisplayMode == IJ.COLOR) 
			{
			colorMode = 2;
			} else if (origDisplayMode == IJ.COMPOSITE) 
			{
			colorMode = 3;
			}
		mySize = myWindow.getBounds();
		totalProjectedSlices = 1;
		myWindow.setVisible(false);
		WindowManager.removeWindow(myWindow);
		myName = imp.getTitle();
		totalTimePoints = imp.getNFrames();
		totalPlanes = imp.getNSlices();
		startSlice = imp.getZ(); 
		lastSlice = startSlice + totalProjectedSlices;
		if (lastSlice > totalPlanes) lastSlice = totalPlanes;

		//create new window with projection
		//This should be done in a better way...
		if (colorMode == 3)			
			{	
			IJ.run(imp, "Z Project...", "start=" + startSlice + " stop=" + lastSlice + "  projection=[Max Intensity]");
			Window myWindowTemp = WindowManager.getCurrentWindow();		
			IJ.run(imp1, "Stack to RGB", "");
			imp3 = WindowManager.getCurrentImage();
			myWindowTemp.dispose();
			previousMode = colorMode;
			}
		else 
			{
			IJ.run(imp, "Z Project...", "start=" + startSlice + " stop=" + lastSlice + "  projection=[Max Intensity]");
			imp3 = WindowManager.getCurrentImage();
			previousMode = colorMode;
			}
		myWindow2 = imp3.getWindow();
		myProjector = new ZProjector();
		/*
		myProjector = new ZProjector();
		myProjector.setImage(imp);
		myProjector.setMethod(ij.plugin.ZProjector.MAX_METHOD);
		myProjector.setStartSlice(1);		
		myProjector.setStopSlice(1);
		myProjector.doHyperStackProjection(false);
		ImagePlus tempImp = myProjector.getProjection();
		tempImp.setTitle(myName + " Projection");
		*/
		ImagePlus tempImp = imp3;
		myWindow2.setImage(tempImp);
		myMagnification = imp.getCanvas().getMagnification();
		tempImp.getCanvas().setMagnification(myMagnification);
		tempImp.updateAndDraw();
		myCanvas = myWindow2.getCanvas();
		myWindow2.setBounds(mySize);
		if (autoThresholdFrames) {
			IJ.run(tempImp, "Enhance Contrast", "saturated=0.35");
			} 
		CustomCanvas cc = new CustomCanvas(tempImp);
		CustomWindow myWindow3 = new CustomWindow(tempImp, cc, imp);
		cc.requestFocus();			
		}




   class CustomCanvas extends ImageCanvas {
   
        CustomCanvas(ImagePlus imp) {
            super(imp);	
        }
    } // CustomCanvas inner class

    class CustomWindow extends ImageWindow implements ActionListener, WindowListener, KeyListener, MouseListener, AdjustmentListener, FocusListener, ItemListener {
    	private Button autoThresholdButton;
    	private Scrollbar MyScrollBar, MyScrollBar2, MyScrollBar3;
    	public Label planeLabel, timeLabel,loopLabel, tLabel;
    	public Panel MyPanel;
    	public ImagePlus myTempImp;
    	public ImageProcessor myTempImpProcessor;
    	public boolean playingFrames = false;
	private Checkbox loopCheckBox;
	public Choice colorChoice;
	public boolean loopPlayBack = true;
    	public Object mousePressedObject;
    	private javax.swing.Timer myTimer, myPressTimer;
    	public int myCounter = 0,  timePoint = 1,  focalPlane = 1, currentChannel = 1, totalChannels = 1;
	ImagePlus myImp, stackImp;
	ImagePlus[] channelImp;

       
	CustomWindow(ImagePlus imp, ImageCanvas ic, ImagePlus imp2) {
            	super(imp, ic); myImp = imp; stackImp = imp2;
		ic.removeKeyListener(IJ.getInstance());
		myWindow2.removeKeyListener(IJ.getInstance());
		myWindow2.addKeyListener(this);
		ic.addMouseListener(this);
		ic.addFocusListener(this);
		ic.addKeyListener(this);
		myWindow2.removeWindowListener(IJ.getInstance());
		myWindow2.addWindowListener(this);
		myWindow2.setBounds(mySize);
		totalChannels = stackImp.getNChannels();
		channelImp = new ImagePlus[totalChannels];
		addPanel();
		//Create ImagePlus for each channel using Duplicator
		for (int channelNumber=0; channelNumber<totalChannels; channelNumber++)
			{
			channelImp[channelNumber] = new Duplicator().run(stackImp, channelNumber+1, channelNumber+1, 1, stackImp.getNSlices(), 1, stackImp.getNFrames());
			}
		movePosition();
        }
    
 	void addPanel() {
             //lay out the bottom controls, scrollbar, and try to place ImageCanvas 
             //in the center using the ImageJ custom layout, ImageLayout, which centers the
             //ImageCanvas, but draws it misaligned with its original, bounding black rectangle!
         
		BorderLayout buttons = new BorderLayout();
		ImageLayout myLayout = new ImageLayout(ic);
		setLayout(buttons);
		Panel MyImagePanel = new Panel();
		MyImagePanel.add(ic);
		setLayout(buttons);
		MyPanel = new Panel();
					
		String MyString = "z: " + focalPlane + "     ";
		planeLabel = new Label(MyString, Label.LEFT);
		MyPanel.add(planeLabel);
		planeLabel.addMouseListener(this);
		MyString = "t: " + timePoint + "      ";
		timeLabel = new Label(MyString, Label.LEFT);
		MyPanel.add(timeLabel);

	
		MyString = "d: ";
		Label depthLabel = new Label(MyString, Label.RIGHT);
		MyPanel.add(depthLabel);

		MyString = "" + totalProjectedSlices;
		projectionDepthField = new TextField(MyString, 5);
		projectionDepthField.addActionListener(this);
		projectionDepthField.addFocusListener(this);
		MyPanel.add(projectionDepthField);

		loopCheckBox = new Checkbox("loop:", true);
		MyPanel.add(loopCheckBox);
		loopCheckBox.addMouseListener(this);

		if (origDisplayMode != -1)
			{
			colorChoice = new Choice();
			colorChoice.add("Grayscale");
			colorChoice.add("Color");
			colorChoice.add("Composite");
 			MyPanel.add(colorChoice);
	 	   	colorChoice.addItemListener(this);
			if (colorMode == 2) 
				{
				colorChoice.select("Color");
				} else if (colorMode == 3) 
				{
				colorChoice.select("Composite");
				}
			}
		/*
		autoThresholdButton = new Button("Auto");
		MyPanel.add(autoThresholdButton);
		autoThresholdButton.addActionListener(this);
 		*/

		Panel cPanel = new Panel();
		BorderLayout cLayout = new BorderLayout(2,0);
		cPanel.setLayout(cLayout);
	                       	
		Panel tPanel = new Panel();
		BorderLayout tLayout = new BorderLayout(2,0);
		tPanel.setLayout(tLayout);
			
		Panel zPanel = new Panel();
		BorderLayout zLayout = new BorderLayout(2,0);
		zPanel.setLayout(zLayout);

		MyScrollBar3 = new Scrollbar(Scrollbar.HORIZONTAL,1,1,1,100);
		MyScrollBar3.addAdjustmentListener(this);
		MyScrollBar3.addMouseListener(this);
		MyScrollBar3.setUnitIncrement(1);
		MyScrollBar3.setBlockIncrement(1);
		MyScrollBar3.setMaximum((int) stackImp.getNChannels()+1);
		MyScrollBar3.setFocusable(false);
		Label cLabel = new Label(" c", Label.RIGHT);
		cPanel.add(cLabel,"West");
		cPanel.add(MyScrollBar3,"Center");
		/*
		Label cLabelPad = new Label("", Label.RIGHT);
		cPanel.add(cLabelPad,"East");
		*/

		MyScrollBar = new Scrollbar(Scrollbar.HORIZONTAL,1,1,1,100);
		MyScrollBar.addAdjustmentListener(this);
		MyScrollBar.addMouseListener(this);
		MyScrollBar.setUnitIncrement(1);
		MyScrollBar.setBlockIncrement(1);
		MyScrollBar.setMaximum((int) totalTimePoints +1);
		MyScrollBar.setFocusable(false);
		tPanel.add(MyScrollBar,"Center");
		/*
		Label tLabelPad = new Label("", Label.RIGHT);
		tPanel.add(tLabelPad,"East");
		*/
	
		Label zLabel = new Label(" z", Label.RIGHT);
		zPanel.add(zLabel,"West");

		MyScrollBar2 = new Scrollbar(Scrollbar.HORIZONTAL,1,1,1,100);
		MyScrollBar2.addAdjustmentListener(this);
		MyScrollBar2.addMouseListener(this);
		MyScrollBar2.setUnitIncrement(1);
		MyScrollBar2.setBlockIncrement(1);
		MyScrollBar2.setMaximum((int) totalPlanes +1);
		MyScrollBar2.setFocusable(false);
		zPanel.add(MyScrollBar2,"Center");
		/*
		Label zLabelPad = new Label("", Label.RIGHT);
		zPanel.add(zLabelPad,"East");
		*/
	
		//Need to replace this; Windows can't deal with speacial characters that work on a Mac...
		tLabel = new Label(" >", Label.RIGHT);
		tPanel.add(tLabel,"West");
		tLabel.addMouseListener(this);

		Panel panelOne = new Panel();
		BorderLayout panelOneLayout = new BorderLayout(0,2);
		panelOne.setLayout(panelOneLayout);	
		if (stackImp.getNChannels() > 1) panelOne.add(cPanel,"North");
		panelOne.add(zPanel,"South");

		Panel panelTwo = new Panel();
		BorderLayout panelTwoLayout = new BorderLayout(0,2);
		panelTwo.setLayout(panelTwoLayout);	
		panelTwo.add(panelOne,"North");
		panelTwo.add(tPanel,"South");

		Panel OuterPanel = new Panel();
		BorderLayout outerLayout = new BorderLayout(0,2);
		OuterPanel.setLayout(outerLayout);	
		OuterPanel.add(panelTwo,"North");
		OuterPanel.add(MyPanel,"South");
		setLayout(buttons);
		add(OuterPanel,"South");
		add(MyImagePanel,"Center");
		pack();
	}

    		
	void movePosition() {
		//get current magnification of projection window
		myMagnification = myImp.getCanvas().getMagnification();
		myRect = myImp.getCanvas().getSrcRect();
		timePoint = stackImp.getT();
		focalPlane = stackImp.getZ();
		timeLabel.setText("t: " + timePoint + "     ");
		MyScrollBar.setValue(timePoint);
		planeLabel.setText("z: " + focalPlane + "     ");
		MyScrollBar2.setValue(focalPlane);
		startSlice = stackImp.getSlice();
		//get min and max of currently displayed frame, in case contrast was changed...
		double myMin = myImp.getDisplayRangeMin();
		//IJ.log("myImp min = " + myMin);
		double myMax = myImp.getDisplayRangeMax();
		//IJ.log("myImp max = " + myMax);
		lastSlice = startSlice + totalProjectedSlices-1;
		if (lastSlice > totalPlanes) lastSlice = totalPlanes;	
		channelImp[currentChannel-1].setT(timePoint);
		ImagePlus tempImp = new ImagePlus();
		if (colorMode != 3) 
			{
			myProjector.setImage(channelImp[currentChannel-1]);
			myProjector.setStartSlice(startSlice);			
			myProjector.setStopSlice(lastSlice);
			myProjector.doHyperStackProjection(false);
			tempImp = myProjector.getProjection();
			if (tempImp == null) {IJ.log("Couldn't create ImagePlus from projection...");}
			if (colorMode == 1) {IJ.run(tempImp, "Grays", "");}
			tempImp.setDisplayRange(myMin, myMax);
			prevImageNotComposite = true;
			}
		else
			{
			myProjector.setImage(stackImp);
			myProjector.setStartSlice(startSlice);		
			myProjector.setStopSlice(lastSlice);
			myProjector.doHyperStackProjection(false);
			tempImp = myProjector.getProjection();	
			if (tempImp == null) {IJ.log("Couldn't create ImagePlus from projection...");}
			tempImp = tempImp.flatten();
			if (prevImageNotComposite) 
				{tempImp.setDisplayRange(0,255); prevImageNotComposite = false;} else
				{tempImp.setDisplayRange(myMin, myMax);}
			}
		ImageProcessor myTempImpProcessor = tempImp.getProcessor();
	        myImp.setProcessor(myTempImpProcessor);
		}

	public void prevPlane() {
				int tempZ = stackImp.getZ();
				if (stackImp.getZ() == 1) return;
				stackImp.setZ(tempZ - 1);
				movePosition();
        }

	public void nextPlane() {
				int tempZ = stackImp.getZ();
				if (stackImp.getZ() == stackImp.getNSlices()) return;
				stackImp.setZ(tempZ + 1);
				movePosition();
        }

	public void lastPlane() {
				int tempZ = stackImp.getNSlices();
				stackImp.setZ(tempZ);
				movePosition();
        }


	public void firstPlane() {
				stackImp.setZ(1);
				movePosition();
        }

        
	public void nextTime() {
				int tempT =stackImp.getT();
				if (stackImp.getT() == stackImp.getNFrames()) return;
				stackImp.setT(tempT + 1);
				movePosition();
        }
        
	public void prevTime() {
				int tempT =stackImp.getT();
				if (stackImp.getT() == 1) return;
				stackImp.setT(tempT - 1);
				movePosition();
        }

	public void firstTime() {
				stackImp.setT(1);
				movePosition();
        }

	public void lastTime() {
				int tempT = stackImp.getNFrames();
				stackImp.setT(tempT);
				movePosition();
        }

	void slideMovie (int slider, int scrollBarNumber) {
		if (scrollBarNumber == 1)
			{
				int tempTime = slider;
				timePoint = tempTime;
				timeLabel.setText("t: " + timePoint + "     ");
				stackImp.setT(timePoint);
				movePosition();
			} else if (scrollBarNumber == 2){
				int tempPlane = slider;
				focalPlane = tempPlane;
				planeLabel.setText("z: " + focalPlane + "     ");
				stackImp.setZ(focalPlane);
				movePosition();
			} else if (scrollBarNumber == 3){
				currentChannel = slider; movePosition();
			}
 	}

	void playMovie(){
            //Create a timer if one doesn't exist.
            if (myTimer==null){
            int ONE_TENTH = 100;
            myTimer = new javax.swing.Timer(ONE_TENTH, new ActionListener() {
            public void actionPerformed(ActionEvent evt) {
	               	 if (timePoint < (int) totalTimePoints) {nextTime();} 
				else if (loopPlayBack) {firstTime();} 
				else if (myTimer.isRunning()){
				tLabel.setText(">");
               			myTimer.stop();
               		 }
                 	}//actionPerformed              
              	});//actionlistener
              	tLabel.setText("||");
		myTimer.start();
        		} else if (myTimer.isRunning()){
 				myTimer.stop();
                 	} else {myTimer.restart();}
		}

         public void keyPressed(KeyEvent e) {	
		keyDown = true;
		int keyCode = e.getKeyCode();
		char keyChar = e.getKeyChar();
		int flags = e.getModifiers();
 			switch (e.getKeyCode())
			{
				case KeyEvent.VK_DOWN:
					if (flags == 1)
					{
					//IJ.log("up arrow; shift key down");
					lastPlane();
					}
					else {prevPlane();}
				break;
				case KeyEvent.VK_UP:
					if (flags == 1)
					{
					firstPlane();
					}
					else {
					nextPlane();
					}
				break;
				
				case KeyEvent.VK_LEFT:
					//IJ.log("flags: " + flags);
					if (flags == 1)
					{
					firstTime();
					}
					else
					if (flags == 8)
					{
					if (currentChannel > 1) 
						{
						currentChannel = currentChannel -1; 
						movePosition();
						MyScrollBar3.setValue(currentChannel);
						}
					}
					else
					{
					prevTime();
					}
					break;
					
				case KeyEvent.VK_RIGHT:
					//IJ.log("flags: " + flags);
					if (flags == 1)
					{
					lastTime();
					}
					else if (flags == 8)
					{
					if (currentChannel < totalChannels) 
						{
						currentChannel = currentChannel + 1;
						movePosition();
						MyScrollBar3.setValue(currentChannel);
						}
					}
					else
					{
					nextTime();
					}
					break;

				case KeyEvent.VK_SPACE:
					if (tLabel.getText() == ">") {
						tLabel.setText("||");
					} else {
						tLabel.setText(">");
						}
					playMovie();
					break;
										
			}//switch
			
	}//keyPressed

	public void keyReleased(KeyEvent e) {keyUp = true;}
	
	public void keyTyped(KeyEvent e) {}

	public void windowClosing(WindowEvent e)
	// If the user tries to close the window, unhide source HyperStack
	{
 		Window w = e.getWindow();
		//need to remove projection window from Window Manager menu
		WindowManager.removeWindow(w);
		w.dispose();	
		//show original window again
		myWindow.setVisible(true);
		WindowManager.addWindow(myWindow);
	}

	public void windowClosed (WindowEvent e) {}
	
	public void windowOpened (WindowEvent e) {}

	public void windowDeactivated(WindowEvent e) {}

	public void windowActivated(WindowEvent e) {}

	public void windowIconified(WindowEvent e) {}

	public void windowDeiconified(WindowEvent e) {}

    	public void mouseMoved(MouseEvent e) {}

    	public void mouseDragged(MouseEvent e) {}
	
   	public void mousePressed(MouseEvent e) {}

    public void mouseReleased(MouseEvent e) {
	Object b = e.getSource();
	       	if (b == MyScrollBar) {stackImp.setT(MyScrollBar.getValue());movePosition();}
		else if (b == MyScrollBar2) {stackImp.setZ(MyScrollBar2.getValue());movePosition();}
		else if (b == MyScrollBar3) {stackImp.setC(MyScrollBar3.getValue());currentChannel = MyScrollBar3.getValue();movePosition();}
		else if (b == tLabel) {
			if (tLabel.getText() == ">") {
				tLabel.setText("||");
				} 
				else {
				tLabel.setText(">" );
				}
			
			playMovie();
			}
			/*
			else if (b == loopLabel) {
			if (loopPlayBack) {loopLabel.setText(">");loopPlayBack = false;}
			else {loopLabel.setText("O");loopPlayBack = true;}
			}
			*/
    }

	public void mouseEntered(MouseEvent e) {}

	public void mouseExited(MouseEvent e) {}

	public void mouseClicked(MouseEvent e) {
        	Object b = e.getSource();
		if (b == loopCheckBox) {
			loopPlayBack = !(loopPlayBack);	
			}
	}

       
        public void adjustmentValueChanged(AdjustmentEvent ae) {
		Object b = ae.getSource();
		if (b == MyScrollBar) {
            		Scrollbar MyScrollBar = (Scrollbar)ae.getAdjustable();
            		slideMovie (MyScrollBar.getValue(), 1);
 		}
		if (b == MyScrollBar2) {
            		Scrollbar MyScrollBar2 = (Scrollbar)ae.getAdjustable();
            		slideMovie (MyScrollBar2.getValue(), 2);
 		}
		if (b == MyScrollBar3) {
            		Scrollbar MyScrollBar3 = (Scrollbar)ae.getAdjustable();
            		slideMovie (MyScrollBar3.getValue(), 3);
 		}
	ic.requestFocus();
        }

       public void actionPerformed(ActionEvent e) {
            	Object b = e.getSource();
		if (b == autoThresholdButton) 
			{
			ImagePlus tempImp = WindowManager.getCurrentImage();
			IJ.run(tempImp, "Enhance Contrast", "saturated=0.35");
			double myMin = myImp.getDisplayRangeMin();
			//IJ.log("myImp min = " + myMin);
			double myMax = myImp.getDisplayRangeMax();
			//IJ.log("myImp max = " + myMax);
			ic.requestFocus();
			}

		else if (b == projectionDepthField) {
						boolean isInt = false;
						try{
							Integer.parseInt(projectionDepthField.getText());
							isInt = true;
						} catch(NumberFormatException ne) {
						isInt = false;
						}
					if (!isInt) {ic.requestFocus();projectionDepthField.setText("" + totalProjectedSlices); return;}
					Integer myInt = new Integer(projectionDepthField.getText());
					if (myInt < 1)
						{
						projectionDepthField.setText("" + 1);
						ic.requestFocus();
						myInt = 1;
						}
					else if (myInt > stackImp.getNSlices())
							{
						projectionDepthField.setText("" + stackImp.getNSlices()); 
						myInt = stackImp.getNSlices();
							}
					totalProjectedSlices = myInt;
					movePosition(); imp3.getCanvas().requestFocusInWindow();
					ic.requestFocus();
					
						}
			
        }

	public void focusGained(FocusEvent e) {
		Object b = e.getSource();
		//IJ.log("Focus gained: " + b);
    	}

    	public void focusLost(FocusEvent e) {
		Object b = e.getSource();
		//IJ.log("Focus lost: " + b);
    	}

	public void itemStateChanged(ItemEvent ie)
        {
	if (colorChoice.getSelectedItem() == "Color") 
		{
		//stackImp.setDisplayMode(IJ.COLOR);
		CompositeImage myComposite = (CompositeImage) stackImp;
		myComposite.setMode(IJ.COLOR);
		colorMode = 2; 
		movePosition();
		//added next lines because contrast is way off when switching
		ImagePlus tempImp = WindowManager.getCurrentImage();
		IJ.run(tempImp, "Enhance Contrast", "saturated=0.35");
		}
		else 
	if (colorChoice.getSelectedItem() == "Grayscale") 
		{
		//stackImp.setDisplayMode(IJ.GRAYSCALE);
		CompositeImage myComposite = (CompositeImage) stackImp;
		myComposite.setMode(IJ.GRAYSCALE);
		colorMode = 1; 
		movePosition();
		//added next lines because contrast is way off when switching
		ImagePlus tempImp = WindowManager.getCurrentImage();
		IJ.run(tempImp, "Enhance Contrast", "saturated=0.35");
		}
		else
	if (colorChoice.getSelectedItem() == "Composite") 
		{
		//stackImp.setDisplayMode(IJ.COMPOSITE); 
		CompositeImage myComposite = (CompositeImage) stackImp;
		myComposite.setMode(IJ.COMPOSITE);
		colorMode = 3; 
		movePosition();
		IJ.run(stackImp, "Enhance Contrast", "saturated=0.35");
		}
	ic.requestFocus();
        }

}//CustomWindow

}

	//Imaris to Hyperstack macro
	//October 2020
	//Jeff Hardin, Univ. of Wisconsin-Madison
	//jdhardin@wisc.edu
	path = File.openDialog("Select a File");
	//print("Path:" + path);
	width=512; height=512;
	Dialog.create("Import Imaris Dataseet");
	Dialog.addCheckbox("Use Virtual Hyperstack", true);
 	Dialog.show();
 	virtualStack = Dialog.getCheckbox();
 	if (virtualStack==true) {
		run("Bio-Formats", "open=[" + path + "] color_mode=Default rois_import=[ROI manager] view=Hyperstack stack_order=XYCZT use_virtual_stack series_1");
 		}
 	else {
	run("Bio-Formats", "open=[" + path + "] color_mode=Default rois_import=[ROI manager] view=Hyperstack stack_order=XYCZT series_1");
 		}
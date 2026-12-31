# ig: native-speaker review

Check meaning, tone marks and natural wording. Safety phrases (drop_, stairs_, guide_lost) first.
Write corrections in the last column, then update web/js/phrases_ng.js.

| key | English | Draft | Correction |
|---|---|---|---|
| nav_start_room | Okay, going to room {room}. I'll read signs and room numbers as we walk. Walk slowly. | Ọ dị mma, anyị na-aga ụlọ {room}. Aga m agụ akara na nọmba ụlọ ka anyị na-aga. Jiri nwayọọ jee. | |
| arrived_room | You're at room {room}. The door is {side}. | Ị rutela ụlọ {room}. Ọnụ ụzọ dị {side}. | |
| door_wrong_way | Room numbers are going away from {room}. Please stop, and turn around slowly. | Nọmba ụlọ na-apụ n'ebe {room} dị. Biko kwụsị, tụgharịa nwayọọ. | |
| unsure | I'm not sure which way to go. Please stop, and turn slowly so I can look around. | Amaghị m ụzọ anyị ga-aga. Biko kwụsị, tụgharịa nwayọọ ka m lee gburugburu. | |
| keep_going | Keep going straight. | Gaa n'ihu kwụ ọtọ. | |
| keep_looking | Keep walking slowly. I'm looking for signs and room numbers. | Jiri nwayọọ jee. A na m achọ akara na nọmba ụlọ. | |
| stopped | Guidance stopped. Tell me where to go when you are ready. | Nduzi akwụsịla. | |
| pos_left | on your left | n'aka ekpe gị | |
| pos_right | on your right | n'aka nri gị | |
| pos_centre | straight ahead | n'ihu gị | |
| start | WayFarer is starting. It adds to your cane. It does not replace it. | WayFarer na-amalite. Ọ na-enyere mkpara gị aka, ọ naghị anọchi ya. | |
| ready | WayFarer is ready. Walk slowly. Tap the screen to hear what is ahead. | WayFarer adịla njikere. Jiri nwayọọ jee ije. Metụ ihuenyo aka ka ị nụ ihe dị n'ihu gị. | |
| loading | Loading the vision models. Please wait. | A na-ebudata usoro ịhụ ụzọ. Biko chere. | |
| guide_lost | Guide lost, please stop. | Onye nduzi furu efu, biko kwụsị. | |
| guide_back | Guide is back. | Onye nduzi alọghachila. | |
| no_camera | I can't use the camera. Please allow camera access, then start again. | Enweghị m ike iji igwefoto. Biko kwe ka e jiri igwefoto, wee malite ọzọ. | |
| no_detector | Hazard detection could not start. Use your cane with extra care. | Nchọpụta ihe egwu amalitebeghị. Jiri mkpara gị kpachara anya nke ukwuu. | |
| no_depth | Head-level detection is off on this phone. Use your cane with extra care. | Nchọpụta ihe dị n'ogo isi agbanyụọla na ekwentị a. Jiri mkpara gị kpachara anya. | |
| describe_none | I don't see anything close in front of you. | Ahụghị m ihe dị nso n'ihu gị. | |
| describe_list | I can see {items}. | A na m ahụ {items}. | |
| and | and | na | |
| nothing_to_repeat | I haven't said anything yet. | Ekwubeghị m ihe ọ bụla. | |
| drop_ahead | Stop. The ground drops right in front of you. Check with your cane. | Kwụsị. Ala na-agbada n'ihu gị ozugbo. Jiri mkpara gị lelee. | |
| drop_gutter | Stop. Open gutter right in front of you. | Kwụsị. Ọwa mmiri mepere emepe dị n'ihu gị ozugbo. | |
| drop_kerb | Stop. Kerb right in front of you. Check with your cane. | Kwụsị. Ọnụ okporo ụzọ dị n'ihu gị ozugbo. Jiri mkpara gị lelee. | |
| drop_pothole | Stop. Hole in the ground right in front of you. | Kwụsị. Olulu dị n'ala n'ihu gị ozugbo. | |
| stairs_unsure | Stairs ahead. I'm not sure if they go up or down. Please stop and check with your cane. | Steepụ dị n'ihu. Amaghị m ma ọ na-arịgo ma ọ na-agbada. Biko kwụsị, jiri mkpara gị lelee. | |
| stairs_up_seen | Stairs going up, {where}. Walk slowly. | Steepụ na-arịgo, {where}. Jiri nwayọọ jee. | |
| stairs_down_seen | Careful. Stairs going down, {where}. Walk slowly. | Kpachara anya. Steepụ na-agbada, {where}. Jiri nwayọọ jee. | |
| stairs_escalator_seen | Escalator, {where}. Walk slowly. | Steepụ na-agagharị, {where}. Jiri nwayọọ jee. | |
| stairs_turn | The stairs are a little to your {side}. Turn slightly {side}. | Steepụ ahụ dị ntakịrị n'{side}. Tụgharịa ntakịrị gaa n'{side}. | |
| stairs_lost | I can't see the stairs any more. Please stop and turn slowly. | Anaghị m ahụ steepụ ahụ ọzọ. Biko kwụsị, tụgharịa nwayọọ. | |
| stairs_up_edge | Stop. The first step is just ahead. Find it with your cane and hold the handrail. Then go up. | Kwụsị. Steepụ mbụ dị n'ihu gị ozugbo. Jiri mkpara gị chọta ya, jide ihe njide aka. Mgbe ahụ rịgoo. | |
| stairs_down_edge | Stop. The stairs go down right in front of you. Find the edge with your cane and hold the handrail. | Kwụsị. Steepụ na-agbada n'ihu gị ozugbo. Jiri mkpara gị chọta ọnụ ya, jide ihe njide aka. | |
| stairs_escalator_edge | Stop. The escalator is just ahead. Hold the handrail and step on carefully. | Kwụsị. Steepụ na-agagharị dị n'ihu gị ozugbo. Jide ihe njide aka, banye nke ọma. | |
| stairs_up_on | Going up. Keep holding the handrail. | Ị na-arịgo. Jidesie ihe njide aka ike. | |
| stairs_down_on | Going down. Keep holding the handrail. | Ị na-agbada. Jidesie ihe njide aka ike. | |
| stairs_escalator_on | On the escalator. Hold the handrail. | Ị nọ n'elu steepụ na-agagharị. Jide ihe njide aka. | |
| stairs_end | The stairs seem to end here. Check with your cane before walking on. | Ọ dị ka steepụ ahụ kwụsịrị ebe a. Jiri mkpara gị lelee tupu ị gaa n'ihu. | |
| label: person | Person | Mmadụ | |
| label: car | Car | Ụgbọala | |
| label: bus | Bus | Bọs | |
| label: truck | Truck | Ụgbọala ibu | |
| label: motorcycle | Motorbike | Ọkada | |
| label: bicycle | Bicycle | Igwe | |
| label: train | Train | Ụgbọ okporo ígwè | |
| label: dog | Dog | Nkịta | |
| label: horse | Horse | Ịnyịnya | |
| label: cow | Cow | Ehi | |
| label: cat | Cat | Pusi | |
| label: chair | Chair | Oche | |
| label: bench | Bench | Oche ogologo | |
| label: dining table | Table | Tebụl | |
| label: potted plant | Plant | Ite osisi | |
| label: fire hydrant | Hydrant | Paịpụ mmiri ọkụ | |
| label: suitcase | Suitcase | Akpa njem | |
| label: couch | Sofa | Oche ezumike | |
| label: obstacle | Obstacle | Ihe mgbochi | |
| label: head | Head-level obstacle | Ihe mgbochi n'ogo isi | |
| label: stairs | Stairs | Steepụ | |
| label: dustbin | Dustbin | Ebe a na-atụ unyi | |
| label: pole | Pole | Osisi okporo | |
| label: pillar | Pillar | Ogidi | |
| label: tree | Tree | Osisi | |
| label: wall | Wall | Mgbidi | |
| label: door | Door | Ọnụ ụzọ | |
| label: glass_door | Glass door | Ọnụ ụzọ iko | |
| label: lift | Lift | Igwe mbuli elu | |
| label: fence | Fence | Ngere | |
| label: barrier | Barrier | Ihe mgbochi ụzọ | |
| label: boxes | Boxes | Igbe | |
| label: bucket | Bucket | Bọket | |
| label: generator | Generator | Jenereto | |
| label: stall | Stall | Obere ụlọ ahịa | |
| label: bush | Bush | Ọhịa | |
| label: signboard | Signboard | Bọọdụ ngosi | |
| label: table | Table | Tebụl | |
| label: stairs_up | Stairs going up | Steepụ na-arịgo | |
| label: stairs_down | Stairs going down | Steepụ na-agbada | |
| label: escalator | Escalator | Steepụ na-agagharị | |
| label: ramp | Ramp | Ụzọ mgbada | |
| label: gutter | Open gutter | Ọwa mmiri mepere emepe | |
| label: pothole | Pothole | Olulu | |
| label: kerb | Kerb | Ọnụ okporo ụzọ | |
| label: puddle | Puddle | Mmiri guzoro | |
